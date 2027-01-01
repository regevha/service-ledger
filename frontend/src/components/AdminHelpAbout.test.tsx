// @vitest-environment jsdom
// SL-240 (issue #675): Admin > Help (a sentence per section, how to report a problem, no outside links) and
// Admin > About (version and build date, set at build time; "development" under Vitest and the dev server).
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { AdminHelp } from './AdminHelp';
import { AdminAbout } from './AdminAbout';
import { subscribeToast } from '../toast';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('Admin Help', () => {
  it('says what each Admin section is for, and opens a section from its name', () => {
    const onSection = vi.fn();
    render(<AdminHelp onSection={onSection} />);
    const help = screen.getByTestId('admin-help');
    for (const name of ['Email intake', 'Translation review', 'Reading accuracy', 'Templates', 'Instruments', 'Field aliases', 'Data export', 'About']) {
      expect(within(help).getAllByRole('button', { name }).length).toBeGreaterThan(0);
    }
    fireEvent.click(within(help).getAllByRole('button', { name: 'Instruments' })[0]);
    expect(onSection).toHaveBeenCalledWith('instruments');
  });

  it('explains and links the local provider only when enabled', () => {
    const onSection = vi.fn();
    const { rerender } = render(<AdminHelp onSection={onSection} />);
    expect(screen.queryByRole('button', { name: 'Model provider' })).toBeNull();
    rerender(<AdminHelp onSection={onSection} providerEnabled />);
    fireEvent.click(screen.getByRole('button', { name: 'Model provider' }));
    expect(onSection).toHaveBeenCalledWith('model-provider');
    expect(screen.getByText(/does not turn live calls on/)).toBeTruthy();
  });

  it('tells how to report a problem with the About details, and links nowhere outside', () => {
    const onSection = vi.fn();
    render(<AdminHelp onSection={onSection} />);
    const steps = screen.getByTestId('admin-help-report');
    expect(steps.textContent).toMatch(/Copy details/);
    fireEvent.click(within(steps).getByRole('button', { name: 'About' }));
    expect(onSection).toHaveBeenCalledWith('about');
    expect(screen.getByTestId('admin-help').querySelectorAll('a').length).toBe(0);
  });
});

describe('Admin About', () => {
  it('shows the version and build date; a dev or test build says "development"', () => {
    render(<AdminAbout />);
    expect(screen.getByTestId('about-version').textContent).toBe('development');
    expect(screen.getByTestId('about-build-date').textContent).toBe('development');
  });

  it('Copy details puts the version and build date on the clipboard', async () => {
    const writeText = vi.fn(async () => undefined);
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } });
    const toasts: string[] = [];
    const stop = subscribeToast((m) => toasts.push(m.text));
    render(<AdminAbout />);
    fireEvent.click(screen.getByTestId('about-copy'));
    await waitFor(() => expect(toasts).toEqual(['Details copied']));
    expect(writeText).toHaveBeenCalledWith('ServiceLedger version development, built development');
    stop();
  });

  it('says so when the browser cannot copy', async () => {
    vi.stubGlobal('navigator', { ...navigator, clipboard: undefined });
    const toasts: string[] = [];
    const stop = subscribeToast((m) => toasts.push(m.text));
    render(<AdminAbout />);
    fireEvent.click(screen.getByTestId('about-copy'));
    await waitFor(() => expect(toasts[0]).toMatch(/Could not copy/));
    stop();
  });
});
