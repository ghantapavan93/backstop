import { vi } from 'vitest';
import { queryClient } from '../api/queryClient';

/**
 * Loads `<App/>` wired to the in-memory mock API (VITE_MOCK=1), ready to render.
 *
 * Call it with a top-level `await` so the work happens while the file is collected,
 * not inside a test's timeout:
 * - every lazily loaded page and the mock server are imported up front. Otherwise the
 *   first test to visit a screen pays for transforming and evaluating that page's
 *   module graph (and the client's dynamic import of the mock server) inside its
 *   `findBy*` window, which a loaded machine stretches past any timeout;
 * - the shared query client retries without waiting. A retried query would otherwise
 *   sit on a real 1 s, then 2 s, backoff timer before the screen could settle.
 */
export async function loadMockApp() {
  vi.stubEnv('VITE_MOCK', '1');
  const pages = import.meta.glob('../pages/*.tsx');
  await Promise.all([import('../mocks/server'), ...Object.values(pages).map((load) => load())]);
  const defaults = queryClient.getDefaultOptions();
  queryClient.setDefaultOptions({ ...defaults, queries: { ...defaults.queries, retryDelay: 0 } });
  const { App } = await import('../App');
  return App;
}
