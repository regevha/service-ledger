import { describe, expect, it } from 'vitest';
import { denyLocalProviderProxy } from '../localProviderDevGuard';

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
});
