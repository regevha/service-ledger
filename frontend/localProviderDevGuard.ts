// Vite rewrites Host and appears as loopback to the API, so enforce the
// picker boundary BEFORE proxying. Other development routes are unchanged.
type Headers = Record<string, string | string[] | undefined>;
function loopback(host: string) {
  return host === 'localhost' || host === '[::1]' || host === '::1' ||
    /^127(?:\.[0-9]{1,3}){3}$/.test(host) || /^::ffff:127(?:\.[0-9]{1,3}){3}$/.test(host);
}
function localAuthority(authority: string, origin = false) {
  try {
    const url = new URL(origin ? authority : 'http://' + authority);
    return ['http:', 'https:'].includes(url.protocol) && !url.username &&
      !url.password && loopback(url.hostname) && (origin || (url.pathname === '/' && !url.search && !url.hash));
  } catch { return false; }
}
export function denyLocalProviderProxy(url: string, address: string | undefined, headers: Headers): boolean {
  let pathname: string;
  try { pathname = decodeURIComponent(new URL(url, 'http://localhost').pathname); }
  catch { return true; }
  const normalized = pathname.replace(/\\/g, '/').replace(/\/+/g, '/');
  if (!normalized.includes('/admin/model-provider')) return false;
  if (!address || !loopback(address) || typeof headers.host !== 'string' || !localAuthority(headers.host)) return true;
  const forwarded = ['forwarded', 'x-forwarded-for', 'x-forwarded-host', 'x-forwarded-proto'];
  if (forwarded.some((name) => name in headers) || headers['sec-fetch-site'] === 'cross-site') return true;
  const origin = headers.origin;
  return origin !== undefined && (typeof origin !== 'string' || !localAuthority(origin, true));
}

type Request = { url?: string; socket: { remoteAddress?: string }; headers: Headers };
type Response = { statusCode: number; end(): unknown };
type Server = { middlewares: { use(handler: (req: Request, res: Response, next: () => void) => void): unknown } };
// `vite preview` takes the dev server's proxy unless it has its own, so the boundary goes on both servers.
export function localProviderBoundary() {
  const guard = (server: Server) => {
    server.middlewares.use((req, res, next) => {
      if (!denyLocalProviderProxy(req.url ?? '', req.socket.remoteAddress, req.headers)) return next();
      res.statusCode = 404;
      res.end();
    });
  };
  return { name: 'local-provider-boundary', configureServer: guard, configurePreviewServer: guard };
}
