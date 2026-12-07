import { loadEnv } from 'vite';
import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

// `npm run dev` proxies /api to the FastAPI backend on :8000, or on BACKSTOP_API_PORT
// when that is set (the same variable docker-compose.yml uses), so the console can run
// beside another service that holds :8000. Pick the console's own port with
// `npm run dev -- --port 5101`.
// `npm run dev:mock` (Vite mode "mock") loads .env.mock → VITE_MOCK=1 and the
// client serves fixtures from src/mocks instead of fetching.
export default defineConfig(({ mode }) => {
  const apiPort = loadEnv(mode, '.', 'BACKSTOP_').BACKSTOP_API_PORT || '8000';
  return {
    plugins: [react(), tailwindcss()],
    server: {
      port: 5173,
      proxy: {
        '/api': {
          target: `http://localhost:${apiPort}`,
          changeOrigin: true,
        },
      },
    },
    build: {
      sourcemap: false,
    },
    test: {
      environment: 'jsdom',
      setupFiles: ['./src/test/setup.ts'],
      include: ['src/**/*.test.{ts,tsx}'],
      css: false,
      // Backstop for a loaded machine; the default is 5 s. See src/test/setup.ts.
      testTimeout: 20_000,
    },
  };
});
