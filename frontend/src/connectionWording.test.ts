import { describe, expect, it } from 'vitest';
import { batchConnectionLost, intakeConnectionLost, isUnreachable } from './connectionWording';

describe('connection wording (issue #476)', () => {
  it('recognises the request that never reached the server', () => {
    expect(isUnreachable('Could not reach the backend at this address. Is it running?')).toBe(true);
    expect(isUnreachable('Reading the fields failed.')).toBe(false);
  });

  it('says offline when the browser knows it, and that the report may keep reading', () => {
    expect(intakeConnectionLost(false)).toMatch(/^You're offline\. The report may keep reading on the server\./);
    expect(intakeConnectionLost(true)).toMatch(/^The server cannot be reached\./);
    expect(intakeConnectionLost(false)).toContain('Reports');
  });

  it('tells the several-files screen that the file can be tried again', () => {
    expect(batchConnectionLost(false)).toBe("You're offline. This file stopped. Press Try again when you're back online.");
  });
});
