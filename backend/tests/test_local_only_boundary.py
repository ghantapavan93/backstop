"""Only a model on this machine may receive real transcripts.

"Local" is decided by where the provider's endpoint points, not by its name: an
``ollama/...`` model behind an OLLAMA_BASE_URL on another host is remote. Synthetic
URLs only; nothing here opens a socket or resolves a name.
"""

from __future__ import annotations

import dataclasses

import pytest

from backstop.harness import providers
from backstop.harness.providers import (
    TRUSTED_OLLAMA_HOSTS_ENV,
    endpoint_is_local,
    is_loopback_url,
    ollama_endpoint_is_local,
    real_data_refusal,
)

LOCAL_MODEL = "ollama/qwen2.5:7b-instruct"
DOCKER_URL = "http://host.docker.internal:11434/v1"


@pytest.fixture(autouse=True)
def _no_trusted_hosts(monkeypatch):
    monkeypatch.delenv(TRUSTED_OLLAMA_HOSTS_ENV, raising=False)


def _point_ollama_at(monkeypatch: pytest.MonkeyPatch, base_url: str) -> None:
    moved = dataclasses.replace(providers.PROVIDERS["ollama"], base_url=base_url)
    monkeypatch.setitem(providers.PROVIDERS, "ollama", moved)


def test_a_remote_ollama_endpoint_may_not_receive_real_transcripts(monkeypatch):
    _point_ollama_at(monkeypatch, "http://gpu-box.example.com:11434/v1")
    refusal = real_data_refusal(LOCAL_MODEL)
    assert refusal is not None, "an ollama/ model on another host was treated as local"
    assert "gpu-box" not in refusal, "the refusal must not echo the configured URL"


def test_the_default_loopback_ollama_endpoint_may_receive_real_transcripts(monkeypatch):
    _point_ollama_at(monkeypatch, "http://127.0.0.1:11434/v1")
    assert real_data_refusal(LOCAL_MODEL) is None


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:11434/v1",
    "http://127.8.9.10:11434/v1",          # all of 127.0.0.0/8 is loopback
    "http://localhost:11434/v1",
    "http://LOCALHOST:11434/v1",
    "https://localhost/v1",
    "http://[::1]:11434/v1",
    "http://[::1]/v1",
])
def test_loopback_endpoints_are_local(url):
    assert is_loopback_url(url)


@pytest.mark.parametrize("url", [
    "http://gpu-box.example.com:11434/v1",  # another host by name
    "http://192.168.1.20:11434/v1",         # a LAN box is not this machine
    "http://10.0.0.5:11434/v1",
    "http://172.17.0.1:11434/v1",           # Docker bridge gateway
    "http://host.docker.internal:11434/v1",  # a name other than localhost; no DNS at policy time
    "http://0.0.0.0:11434/v1",
    "http://[::]:11434/v1",
    "http://[2001:db8::1]:11434/v1",
    "http://localhost.evil.com:11434/v1",
    "http://127.0.0.1.nip.io:11434/v1",
    "http://evil.com#@localhost:11434/v1",
    "http://evil.com?@localhost:11434/v1",
    "http://localhost@evil.com:11434/v1",
    "http://localhost:11434@evil.com/v1",
    "http://user:pw@localhost:11434/v1",    # userinfo is refused outright: no parser games
    "http://localhost\\@evil.com/v1",
    "http://local%68ost:11434/v1",
    "http://localhost.:11434/v1",
    "http://127.1:11434/v1",                # shorthand some resolvers expand; refused, not guessed
    "http://2130706433:11434/v1",
])
def test_remote_and_misleading_endpoints_are_not_local(url):
    assert not is_loopback_url(url)


@pytest.mark.parametrize("url", [
    "",
    "   ",
    "localhost:11434",                      # no scheme
    "127.0.0.1",
    "ftp://127.0.0.1/v1",
    "http://",
    "http:///v1",
    "http://[::1/v1",                       # broken IPv6 literal
    "http://localhost:notaport/v1",
    "http://localhost:99999/v1",
])
def test_unparseable_endpoints_fail_closed(url):
    assert not is_loopback_url(url)


@pytest.mark.parametrize("url", ["http://192.168.1.20:11434/v1", "http://localhost@evil.com/v1", "not a url"])
def test_every_non_loopback_endpoint_is_refused_real_data(monkeypatch, url):
    _point_ollama_at(monkeypatch, url)
    assert real_data_refusal(LOCAL_MODEL) is not None


# ---------------------------------------------------------------- operator-trusted hosts


def test_a_trusted_host_counts_as_local_for_real_transcripts(monkeypatch):
    _point_ollama_at(monkeypatch, DOCKER_URL)
    assert real_data_refusal(LOCAL_MODEL) is not None and not ollama_endpoint_is_local()
    monkeypatch.setenv(TRUSTED_OLLAMA_HOSTS_ENV, "host.docker.internal")
    assert real_data_refusal(LOCAL_MODEL) is None and ollama_endpoint_is_local()


@pytest.mark.parametrize("trusted", ["host.docker.internal", " HOST.docker.internal ",
                                     "gpu-box.lan, host.docker.internal", ",host.docker.internal,"])
def test_the_trust_list_is_comma_separated_and_case_insensitive(monkeypatch, trusted):
    monkeypatch.setenv(TRUSTED_OLLAMA_HOSTS_ENV, trusted)
    assert endpoint_is_local(DOCKER_URL)


@pytest.mark.parametrize("url", [
    "http://host.docker.internal.evil.com:11434/v1",
    "http://evil-host.docker.internal:11434/v1",
    "http://xhost.docker.internal:11434/v1",
    "http://host.docker.internal.:11434/v1",
    "http://host.docker.internal@evil.com:11434/v1",
    "http://evil.com@host.docker.internal:11434/v1",  # userinfo is refused even before a trusted host
    "http://evil.com#@host.docker.internal:11434/v1",
    "ftp://host.docker.internal/v1",
    "http://host.docker.internal:notaport/v1",
])
def test_near_misses_of_a_trusted_host_stay_remote(monkeypatch, url):
    monkeypatch.setenv(TRUSTED_OLLAMA_HOSTS_ENV, "host.docker.internal")
    assert not endpoint_is_local(url)
    _point_ollama_at(monkeypatch, url)
    assert real_data_refusal(LOCAL_MODEL) is not None


@pytest.mark.parametrize("trusted", ["*.docker.internal", "*", "", " , "])
def test_wildcards_and_empty_entries_trust_nothing(monkeypatch, trusted):
    monkeypatch.setenv(TRUSTED_OLLAMA_HOSTS_ENV, trusted)
    assert not endpoint_is_local(DOCKER_URL)


def test_trusting_a_host_does_not_trust_another(monkeypatch):
    monkeypatch.setenv(TRUSTED_OLLAMA_HOSTS_ENV, "gpu-box.lan")
    assert endpoint_is_local("http://gpu-box.lan:11434/v1")
    assert not endpoint_is_local(DOCKER_URL)
    assert not endpoint_is_local("http://gpu-box.lan.evil.com:11434/v1")
