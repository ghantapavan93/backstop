"""Record the product demo: a prompt fix that passes on development calls and fails held out.

Drives the real console with Playwright (Chromium) and records a 1920x1080 WebM. Every
number on screen comes from the running API; the model outputs are recorded cassettes
replayed offline, and the video says so once. Nothing here clicks a control that writes.

Prerequisites (see docs/DEMO.md for the full sequence):

    backstop demo                                    # seed + the eleven demo runs
    backstop serve --port 8000 --demo-today 2026-09-30
    cd frontend && npm run dev                       # console on :5173
    pip install playwright && python -m playwright install chromium

Then, from the repository root:

    python scripts/record_demo.py --base-url http://localhost:5173 --out demo-out

``--chromium`` points at an existing Chromium/Chrome binary instead of Playwright's own.
The script prints the WebM path and writes ``scenes.json`` (scene start times in seconds
from the start of the recording) next to it. Convert and trim with FFmpeg; the command is
in docs/DEMO.md.

The overlay drawn on top of the page (pointer, step captions, outlines) is presentation
only: it never changes the page, and every navigation is a real click on the console.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import Locator, Page, sync_playwright

VIEWPORT = {"width": 1920, "height": 1080}
MODEL = "ollama/qwen2.5:7b-instruct"
HELD_OUT_CALL = "H037"  # a held-out v3 failure: the demo account (an engineer) is refused it
EVIDENCE_CALL = "T006"  # a development call where the model's own times contradict its verdict
CONTRACT = "C-TPMO-01"

RECORDED_LABEL = "Recorded model output (Qwen2.5 7B, Sept 2026), replayed offline. No live inference in this video."

# Presentation layer: a pointer that glides to each real click, one caption line, an
# outline around what a caption refers to, and a small label. Re-installed on every
# document load; the console is a single-page app, so it normally loads once.
OVERLAY_JS = r"""
(() => {
  if (window.__demo) return;
  const css = `
    #demo-layer { position: fixed; inset: 0; pointer-events: none; z-index: 2147483647; font-family: Inter, system-ui, sans-serif; }
    #demo-cursor { position: absolute; width: 22px; height: 22px; margin: -3px 0 0 -3px; transition: left .7s cubic-bezier(.4,0,.2,1), top .7s cubic-bezier(.4,0,.2,1); }
    #demo-cursor.press { transform: scale(.85); }
    #demo-caption { position: absolute; left: 50%; bottom: 34px; transform: translate(-50%, 12px); max-width: 1240px; padding: 14px 26px;
      border-radius: 10px; background: rgba(20, 27, 66, .94); color: #fff; font-size: 23px; line-height: 1.35; font-weight: 500;
      text-align: center; opacity: 0; transition: opacity .45s ease, transform .45s ease; box-shadow: 0 10px 30px rgba(0,0,0,.25); }
    #demo-caption.show { opacity: 1; transform: translate(-50%, 0); }
    #demo-badge { position: absolute; right: 24px; bottom: 24px; padding: 6px 12px; border-radius: 6px; background: rgba(255,255,255,.95);
      border: 1px solid #c9cde0; color: #3b4266; font-size: 13px; opacity: 0; transition: opacity .4s ease; }
    #demo-badge.show { opacity: 1; }
    .demo-ring { position: absolute; border: 3px solid #e0a100; border-radius: 8px; box-shadow: 0 0 0 4px rgba(224,161,0,.18);
      opacity: 0; transition: opacity .35s ease; }
    .demo-ring.show { opacity: 1; }
  `;
  const style = document.createElement('style');
  style.textContent = css;
  const layer = document.createElement('div');
  layer.id = 'demo-layer';
  layer.innerHTML = `
    <svg id="demo-cursor" viewBox="0 0 24 24" style="left:1500px;top:640px">
      <path d="M3 2l7 18 2.6-7.4L20 10z" fill="#141b42" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/>
    </svg>
    <div id="demo-caption"></div>
    <div id="demo-badge"></div>`;
  const mount = () => { document.head.appendChild(style); document.body.appendChild(layer); };
  if (document.body) mount(); else document.addEventListener('DOMContentLoaded', mount);
  const $ = (id) => document.getElementById(id);
  window.__demo = {
    move(x, y) { const c = $('demo-cursor'); c.style.left = x + 'px'; c.style.top = y + 'px'; },
    press() { const c = $('demo-cursor'); c.classList.add('press'); setTimeout(() => c.classList.remove('press'), 160); },
    caption(text) {
      const el = $('demo-caption');
      if (!text) { el.classList.remove('show'); return; }
      el.textContent = text; el.classList.add('show');
    },
    badge(text) { const el = $('demo-badge'); if (text) { el.textContent = text; el.classList.add('show'); } else el.classList.remove('show'); },
    ring(rects) {
      document.querySelectorAll('.demo-ring').forEach((r) => r.remove());
      for (const r of rects || []) {
        const el = document.createElement('div');
        el.className = 'demo-ring';
        Object.assign(el.style, { left: (r.x - 8) + 'px', top: (r.y - 6) + 'px', width: (r.width + 16) + 'px', height: (r.height + 12) + 'px' });
        layer.appendChild(el);
        requestAnimationFrame(() => el.classList.add('show'));
      }
    },
    scrollMain(delta, ms) {
      const main = document.querySelector('main');
      const from = main.scrollTop, to = Math.max(0, Math.min(from + delta, main.scrollHeight - main.clientHeight));
      return new Promise((done) => {
        const t0 = performance.now();
        const step = (now) => {
          const k = Math.min(1, (now - t0) / ms), e = k < .5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
          main.scrollTop = from + (to - from) * e;
          if (k < 1) requestAnimationFrame(step); else done(main.scrollTop);
        };
        requestAnimationFrame(step);
      });
    },
  };
})();
"""


class Director:
    """Paces the recording and keeps a scene log with times from the start of the video."""

    def __init__(self, page: Page, t0: float):
        self.page, self.t0, self.scenes, self.waits = page, t0, [], []

    def scene(self, name: str) -> None:
        self.scenes.append({"scene": name, "t": round(time.monotonic() - self.t0, 2)})
        print(f"[{self.scenes[-1]['t']:6.2f}s] {name}", flush=True)

    def hold(self, seconds: float) -> None:
        self.page.wait_for_timeout(int(seconds * 1000))

    def caption(self, text: str | None, hold: float = 0.0) -> None:
        self.page.evaluate("t => window.__demo.caption(t)", text)
        if hold:
            self.hold(hold)

    def ring(self, *locators: Locator) -> None:
        rects = [loc.bounding_box() for loc in locators]
        self.page.evaluate("r => window.__demo.ring(r)", [r for r in rects if r])

    def unring(self) -> None:
        self.page.evaluate("() => window.__demo.ring([])")

    def bring_into_view(self, loc: Locator, top: int = 260, ms: int = 1400) -> None:
        """Smooth-scroll the console's main pane so ``loc`` sits ``top`` px from the top."""
        loc.wait_for(state="visible")
        box = loc.bounding_box()
        if box is None:
            raise RuntimeError("element has no box")
        delta = box["y"] - top
        if abs(delta) > 4:
            self.page.evaluate("([d, ms]) => window.__demo.scrollMain(d, ms)", [delta, ms])
            self.hold(0.25)

    def click(self, loc: Locator, ready: Locator, settle: float = 0.6) -> None:
        """Glide the pointer to the element, click it for real, and wait until ``ready``
        is visible. The wait is logged: a long one is real latency and must be labelled
        (or the take discarded), never cut silently."""
        loc.scroll_into_view_if_needed()
        box = loc.bounding_box()
        if box is None:
            raise RuntimeError("element has no box")
        self.page.evaluate("([x, y]) => window.__demo.move(x, y)",
                           [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2])
        self.hold(0.9)
        self.page.evaluate("() => window.__demo.press()")
        loc.click()
        start = time.monotonic()
        ready.first.wait_for(state="visible", timeout=60_000)
        self.page.wait_for_load_state("networkidle")
        waited = round(time.monotonic() - start, 2)
        self.waits.append({"after": self.scenes[-1]["scene"] if self.scenes else "start", "seconds": waited})
        if waited > 2.5:
            print(f"  slow page: waited {waited}s for {ready}", flush=True)
        self.hold(settle)


def demo_runs(api: str, user: str) -> dict[str, str]:
    """Find the four Qwen2.5 7B prompt runs (v2/v3 on development and held-out calls)."""
    token = base64.b64encode(f"{user}:{user}".encode()).decode()
    req = urllib.request.Request(f"{api}/api/runs?limit=200", headers={"Authorization": f"Basic {token}"})
    with urllib.request.urlopen(req, timeout=30) as resp:  # the caller's local console URL
        body = json.load(resp)
    runs = body["items"] if isinstance(body, dict) else body
    found: dict[str, str] = {}
    for run in runs:  # newest first: keep the latest of each
        if run["model_id"] != MODEL or run["adapter"] != "cassette" or run["status"] != "COMPLETE":
            continue
        key = f"{run['corpus']}-v{run['prompt_version']}"
        found.setdefault(key, run["id"])
    missing = {"synthetic-v2", "synthetic-v3", "holdout-v2", "holdout-v3"} - found.keys()
    if missing:
        sys.exit(f"missing demo runs {sorted(missing)}: run `backstop demo` against this API first")
    return found


def sign_in_script(user: str) -> str:
    # The console keeps Basic credentials in sessionStorage; setting them opens the product
    # signed in as the demo account instead of on the login form.
    return (f"sessionStorage.setItem('backstop.auth', "
            f"JSON.stringify({{username: {json.dumps(user)}, password: {json.dumps(user)}}}))")


def warm(browser, base: str, user: str, runs: dict[str, str]) -> None:
    """Open every page the demo visits once, unrecorded. A Vite dev server compiles each
    route on first request; this keeps that one-off compile out of the video."""
    context = browser.new_context(viewport=VIEWPORT)
    context.add_init_script(sign_in_script(user))
    page = context.new_page()
    for path in ("/", f"/runs/compare?a={runs['synthetic-v2']}&b={runs['synthetic-v3']}",
                 f"/runs/compare?a={runs['holdout-v2']}&b={runs['holdout-v3']}",
                 f"/runs/{runs['holdout-v3']}/transcripts/{HELD_OUT_CALL}", f"/runs/{runs['holdout-v3']}",
                 "/runs", f"/runs/{runs['synthetic-v3']}", f"/review?run={runs['synthetic-v3']}"):
        page.goto(base + path)
        page.wait_for_load_state("networkidle")
    context.close()


def record(base: str, out: Path, chromium: str | None, user: str) -> Path:
    runs = demo_runs(base, user)
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chromium) if chromium else pw.chromium.launch()
        warm(browser, base, user, runs)
        context = browser.new_context(viewport=VIEWPORT, device_scale_factor=1, record_video_dir=str(out),
                                      record_video_size=VIEWPORT, color_scheme="light")
        context.add_init_script(sign_in_script(user))
        context.add_init_script(OVERLAY_JS)
        page = context.new_page()
        t0 = time.monotonic()
        d = Director(page, t0)

        # ---- 1. The change: prompt v2 -> v3 on the change-trigger overview.
        page.goto(f"{base}/")
        page.wait_for_load_state("networkidle")
        page.get_by_text("PROMPT CHANGED", exact=False).first.wait_for()
        d.hold(0.8)
        d.scene("home")
        page.evaluate("t => window.__demo.badge(t)", RECORDED_LABEL)
        compare_dev = page.locator(f'a[href*="a={runs["synthetic-v2"]}"][href*="b={runs["synthetic-v3"]}"]').first
        prompt_card = compare_dev.locator("xpath=ancestor::*[contains(@class,'card')][1]")
        d.ring(prompt_card)
        d.caption("A prompt change: v3 rewrites one line of v2 to fix the model's disclaimer judgments.", hold=4.2)
        d.unring()
        d.caption(None)
        sig_list = page.locator('ul[aria-label="Per-contract significance"]')
        d.click(compare_dev, ready=sig_list, settle=1.0)
        page.evaluate("() => window.__demo.badge(null)")

        # ---- 2. Development calls: it looks fixed.
        d.scene("development")
        d.caption("The comparison leads with the held-out check; first, the development calls.", hold=3.6)
        sig_row = sig_list.locator("> li", has_text=CONTRACT).first
        d.bring_into_view(sig_row, top=380, ms=1600)
        d.ring(sig_row)
        d.caption("On the 60 development calls, read while writing v3, wrong disclaimer judgments fall 20 → 5. "
                  "It looks fixed.", hold=5.0)
        d.unring()
        d.caption(None)

        # ---- 3. Held-out calls: the same change, on calls not used while writing v3.
        d.scene("held-out side by side")
        banner = page.get_by_role("note", name="Held-out check")
        d.bring_into_view(banner, top=330, ms=1600)
        table = page.get_by_role("table", name="Development versus held-out")
        row = table.get_by_role("row").filter(has_text=CONTRACT).first
        d.ring(row)
        d.caption("On 60 held-out calls, not used while writing v3, failures rise 5 → 24 (p = 3.8 × 10⁻⁶): "
                  "v3 is significantly worse here.", hold=5.5)
        d.caption("v2's own error rate also differs between the sets, 20 vs 5. One generation per call "
                  "can't rank these prompts.", hold=5.5)
        d.unring()
        d.caption(None)
        cell = page.locator(f'a[aria-label^="{HELD_OUT_CALL} · {CONTRACT}:"]').first
        d.click(banner.get_by_role("link", name="Open held-out comparison"), ready=cell, settle=1.0)

        d.scene("held-out comparison")
        matrix_row = cell.locator("xpath=ancestor::tr[1]")
        d.bring_into_view(matrix_row, top=420, ms=2200)
        d.ring(matrix_row)
        d.caption("Only the prompt changed. 19 held-out calls that v2 judged correctly now fail under v3.", hold=4.5)
        d.unring()
        d.caption(None)
        refusal = page.get_by_role("alert").filter(has_text="restricted")
        d.click(cell, ready=refusal, settle=0.8)

        # ---- 4. The held-out calls stay out of prompt writing.
        d.scene("held-out access")
        d.ring(refusal)
        d.caption("Held-out calls stay out of prompt writing: the server lets only an admin open one. "
                  "Everyone sees the results.", hold=5.0)
        d.unring()
        d.caption(None)

        # ---- 5. The gate.
        d.click(page.locator(f'a[href="/runs/{runs["holdout-v3"]}"]').first,
                ready=page.get_by_text("Review tasks opened", exact=True), settle=1.0)
        d.scene("gate")
        header = page.locator("main h1").first.locator("xpath=..")
        d.ring(header)
        d.caption("The gate is RED: a release-blocking contract fails, so v3 cannot ship. "
                  "v2 is RED as well; the gate blocks both.", hold=5.0)
        d.unring()
        tasks = page.locator("text=Review tasks opened").first.locator("xpath=..")
        d.ring(tasks)
        d.caption("Held-out failures open no review tasks, so reviewers never work from those calls.", hold=4.0)
        d.unring()
        d.caption(None)

        # ---- 6. Who decides next: the development run's review tasks.
        run_id_cell = page.locator("main tbody tr").get_by_text(runs["synthetic-v3"][:8], exact=True)
        d.click(page.get_by_role("link", name="Runs", exact=True).first, ready=run_id_cell, settle=0.8)
        d.scene("runs")
        # Rows on the runs list open the run; click the short id of the development v3 run.
        review_link = page.get_by_role("link", name="Review tasks from this run")
        d.click(run_id_cell.first, ready=review_link, settle=1.6)
        group_button = page.locator("main button[aria-expanded]").filter(has_text=f"{CONTRACT} ·").first
        d.click(review_link, ready=group_button, settle=1.0)
        d.scene("review")
        d.ring(group_button)
        d.caption("Each blocking failure on development calls becomes a review task with an owner. "
                  "Overriding one needs a second person's approval.", hold=6.0)
        d.unring()
        d.caption(None)
        task_row = page.locator("main tr[data-clickable]").filter(
            has=page.get_by_text(EVIDENCE_CALL, exact=True)).first
        d.click(group_button, ready=task_row, settle=0.8)

        # ---- 7. The evidence on one call.
        check = page.get_by_text("Deterministic check", exact=False).first.locator("xpath=..")
        d.click(task_row, ready=check, settle=1.2)
        d.scene("evidence")
        basis = page.locator("text=Model basis (what the prompt applied)").first.locator("xpath=..")
        d.ring(check, basis)
        d.caption("On development call T006 the model wrote “25s < 117s”, then judged the call non-compliant. "
                  "The check says compliant.", hold=6.5)
        d.unring()
        d.caption("Development calls: fewer errors. Held-out calls: more. The gate: neither prompt ships.",
                  hold=4.5)
        d.caption(None, hold=1.2)
        d.scene("end")

        video = page.video
        context.close()
        browser.close()
        path = Path(video.path()) if video else None
    if path is None:
        sys.exit("no video was recorded")
    (out / "scenes.json").write_text(json.dumps({"video": path.name, "runs": runs, "scenes": d.scenes,
                                                 "waits_after_click": d.waits}, indent=2),
                                     encoding="utf-8")
    return path


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base-url", default="http://localhost:5173", help="console URL (the dev server proxies /api)")
    ap.add_argument("--out", default="demo-out", type=Path, help="directory for the WebM and scenes.json")
    ap.add_argument("--chromium", default=os.environ.get("BACKSTOP_DEMO_CHROMIUM"),
                    help="Chromium/Chrome executable; default: Playwright's bundled Chromium")
    ap.add_argument("--user", default="engineer", help="demo account (password equals the name)")
    args = ap.parse_args()
    path = record(args.base_url.rstrip("/"), args.out, args.chromium, args.user)
    print(f"video: {path}")


if __name__ == "__main__":
    main()
