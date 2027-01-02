import { describe, expect, it, vi } from 'vitest';
import { denyLocalProviderProxy, localProviderBoundary } from '../localProviderDevGuard';

describe('development proxy local provider boundary', () => {
  const path = '/admin/model-provider/job-limit';
  const host = { host: '127.0.0.1:5207' };
  it('permits direct loopback use and mapped IPv4 loopback', () => {
    expect(denyLocalProviderProxy(path, '127.0.0.1', host)).toBe(false);
    expect(denyLocalProviderProxy(path, '::ffff:127.0.0.1', { host: '[::1]:5207', origin: 'http://[::1]:5207' })).toBe(false);
  });
  it('rejects LAN addresses, hostile Host, forwarded headers, cross-site Origin', () => {
    expect(denyLocalProviderProxy(path, '192.0.2.1', host)).toBe(true);
    expect(denyLocalProviderProxy(path, '127.0.0.1', { host: 'attacker.example' })).toBe(true);
    expect(denyLocalProviderProxy(path, '127.0.0.1', { ...host, forwarded: 'for=127.0.0.1' })).toBe(true);
    expect(denyLocalProviderProxy(path, '127.0.0.1', { ...host, origin: 'https://elsewhere.invalid' })).toBe(true);
    expect(denyLocalProviderProxy(path, '127.0.0.1', { ...host, 'sec-fetch-site': 'cross-site' })).toBe(true);
    expect(denyLocalProviderProxy('/admin%2fmodel-provider', '192.0.2.1', host)).toBe(true);
    expect(denyLocalProviderProxy('/reports', '192.0.2.1', host)).toBe(false);
  });
  it.each(['configureServer', 'configurePreviewServer'] as const)('guards the server of %s before its proxy', (hook) => {
    const use = vi.fn();
    localProviderBoundary()[hook]({ middlewares: { use } });
    const handle = use.mock.calls[0][0];
    const answer = (remoteAddress: string) => {
      const res = { statusCode: 200, end: vi.fn() };
      const next = vi.fn();
      handle({ url: path, socket: { remoteAddress }, headers: host }, res, next);
      return { status: res.statusCode, ended: res.end.mock.calls.length, passed: next.mock.calls.length };
    };
    expect(answer('192.0.2.1')).toEqual({ status: 404, ended: 1, passed: 0 });
    expect(answer('127.0.0.1')).toEqual({ status: 200, ended: 0, passed: 1 });
  });
});
