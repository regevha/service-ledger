// @vitest-environment jsdom
// SL-240 (issue #675): Templates and Instruments have no tab of their own on any screen size; Admin is the way in.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { TopbarTabs } from './TopbarTabs';

function setPhone(phone: boolean) {
  window.matchMedia = ((query: string) => ({
    matches: phone,
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  })) as unknown as typeof window.matchMedia;
}

afterEach(cleanup);

describe('TopbarTabs (SL-240)', () => {
  it.each([
    ['wide screen', false],
    ['phone', true],
  ])('has no Templates or Instruments tab on a %s', (_name, phone) => {
    setPhone(phone);
    render(<TopbarTabs view="home" onSelect={() => {}} />);
    expect(screen.queryByTestId('tab-templates')).toBeNull();
    expect(screen.queryByTestId('tab-instruments')).toBeNull();
    expect(screen.queryByText('Templates')).toBeNull();
    expect(screen.queryByText('Instruments')).toBeNull();
    expect(screen.getByTestId('tab-admin')).toBeTruthy();
  });

  it('keeps the other tabs in order, with the phone More tab last', () => {
    setPhone(false);
    render(<TopbarTabs view="home" onSelect={() => {}} />);
    const ids = Array.from(document.querySelectorAll('.view-tabs > .view-tab')).map((b) => b.getAttribute('data-testid'));
    expect(ids).toEqual(['tab-home', 'tab-new', 'tab-reports', 'tab-analytics', 'tab-admin', 'tab-more']);
  });

  it('on a phone, the More tab shows it leads to Admin while an Admin screen (Templates, Instruments) is open', () => {
    setPhone(true);
    const onSelect = vi.fn();
    render(<TopbarTabs view="admin" onSelect={onSelect} />);
    const more = screen.getByTestId('tab-more');
    expect(more.className).toMatch(/\bwithin\b/);
    more.click();
    expect(onSelect).toHaveBeenCalledWith('more');
  });
});
