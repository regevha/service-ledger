import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'
import istanbul from 'vite-plugin-istanbul'
import { execSync } from 'node:child_process'
import { denyLocalProviderProxy } from './localProviderDevGuard.js'

// https://vite.dev/config/
//
// Coverage (npm run test:e2e:coverage): with COVERAGE=1 the source is
// instrumented with Istanbul so the Playwright suite can read
// window.__coverage__ from each page (see tests/e2e/coverage.ts). Off by
// default — instrumented code is slower and bigger, so normal dev and e2e
// runs never see it.
const coverage = process.env.COVERAGE === '1'

// Same-origin API for local use (README, "Running through one port"): with VITE_API_BASE_URL set to
// the empty string, the app asks for /reports, /analytics/... on the dev server's own port and Vite
// forwards everything that is not a Vite or asset request to API_PROXY_TARGET. For a browser that can
// reach only the dev server's port (a browser pane, a forwarded port). Off in every other case, so
// plain `npm run dev`, Vitest and Playwright behave as before.
const sameOriginApi = process.env.VITE_API_BASE_URL === ''
// face-detector/ is the self-hosted face model (report photos, SL-162), served from public/.
const viteOwn = /^\/($|@|src\/|node_modules\/|assets\/|face-detector\/|__|index\.html)|\.(ts|tsx|css|svg|ico|png|js|map|wasm)(\?|$)/

// Admin > About (SL-240): the version and build date. APP_VERSION wins when it is set (a release tag, say);
// otherwise a build and the dev server show the commit they run from (owner, Jan 1: the WSL dev server too).
// The build date is fixed by a build; the dev server says "development". Vitest says "development" for both.
function commitVersion(): string {
  try {
    return execSync('git rev-parse --short HEAD', { stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim() || 'unknown'
  } catch {
    return 'unknown'
  }
}

export default defineConfig(({ command }) => ({
  define: {
    __APP_VERSION__: JSON.stringify(process.env.APP_VERSION || (process.env.VITEST ? 'development' : commitVersion())),
    __BUILD_DATE__: JSON.stringify(command === 'build' ? new Date().toISOString() : 'development'),
  },
  plugins: [
    react(),
    ...(sameOriginApi ? [{
      name: 'local-provider-boundary',
      configureServer(server: import('vite').ViteDevServer) {
        server.middlewares.use((req, res, next) => {
          if (!denyLocalProviderProxy(req.url ?? '', req.socket.remoteAddress, req.headers)) return next();
          res.statusCode = 404;
          res.end();
        });
      },
    }] : []),
    ...(coverage
      ? [istanbul({ include: 'src/*', exclude: ['node_modules', 'src/generated/*', 'src/**/*.test.ts'], extension: ['.ts', '.tsx'], requireEnv: false, forceBuildInstrument: false })]
      : []),
  ],
  server: sameOriginApi
    ? {
        proxy: {
          '/': {
            target: process.env.API_PROXY_TARGET ?? 'http://localhost:8000',
            changeOrigin: true,
            bypass: (req) => (viteOwn.test(req.url ?? '') ? req.url : undefined),
          },
        },
      }
    : undefined,
  // Unit tests (npm test) for pure modules under src/, and component tests
  // (src/**/*.test.tsx) that render a component with Testing Library. Each
  // component test opts in to jsdom with a `// @vitest-environment jsdom` first
  // line, so the pure tests keep the faster node environment. Playwright's
  // testDirs all live under tests/, so the two runners never see each other's files.
  test: {
    environment: 'node',
    include: ['src/**/*.test.ts', 'src/**/*.test.tsx'],
  },
}))
