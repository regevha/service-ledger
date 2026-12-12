import { describe, expect, it } from 'vitest';
import { alwaysOnWarningHours, type WorkerStatus } from './api/workerStatus';

const status = (over: Partial<WorkerStatus>): WorkerStatus => ({
  mode: 'always_on',
  always_on_uptime_hours: 25.4,
  warn_after_hours: 24,
  warning: true,
  ...over,
});

describe('always-on worker notice', () => {
  it('is shown above the threshold, in whole hours', () => expect(alwaysOnWarningHours(status({}))).toBe(25));
  it('is hidden below the threshold', () => expect(alwaysOnWarningHours(status({ always_on_uptime_hours: 3.2, warning: false }))).toBeNull());
  it('is hidden in on-demand mode', () => expect(alwaysOnWarningHours(status({ mode: 'on_demand', always_on_uptime_hours: null, warning: false }))).toBeNull());
  it('is hidden in on-demand mode even if a warning were sent', () => expect(alwaysOnWarningHours(status({ mode: 'on_demand' }))).toBeNull());
  it('is hidden when no live worker has reported', () => expect(alwaysOnWarningHours(status({ always_on_uptime_hours: null }))).toBeNull());
  it('is hidden before the status has loaded or when it failed to load', () => expect(alwaysOnWarningHours(null)).toBeNull());
});
