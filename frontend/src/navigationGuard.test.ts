// @vitest-environment jsdom
// SL-194: the "leave without saving?" guard for forms, and the browser's own question on a reload.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { createElement, type ReactNode } from 'react';
import { act, cleanup, fireEvent, render, renderHook, screen } from '@testing-library/react';
import {
  combineGuards,
  hasUnsavedEdits,
  NavigationGuardContext,
  useFormLeaveGuard,
  useNavigationGuard,
  type LeaveGuard,
  type NavigationGuardApi,
} from './navigationGuard';
import { MakersManager } from './components/MakersManager';

vi.mock('./api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./api')>()),
  listManufacturers: vi.fn(async () => [
    { id: 'm1', name: 'Acme Optics', aliases: [], instrument_count: 0, model_count: 0 },
  ]),
  createManufacturer: vi.fn(async () => ({ id: 'm2', name: 'Zeta Lasers', aliases: [], instrument_count: 0, model_count: 0 })),
}));

afterEach(cleanup);

const saved = () => Promise.resolve(true);

/** A stand-in for App: keeps the last guard it was told about, and runs `leave` at once unless told to hold it. */
function fakeApp() {
  const state: { guard: LeaveGuard | null; held: (() => void) | null; hold: boolean } = { guard: null, held: null, hold: false };
  const api: NavigationGuardApi = {
    setGuard: (g) => {
      state.guard = g;
    },
    confirmLeave: (leave) => {
      if (state.hold && state.guard?.dirty) state.held = leave;
      else leave();
    },
  };
  const wrapper = ({ children }: { children: ReactNode }) => createElement(NavigationGuardContext.Provider, { value: api }, children);
  return { state, api, wrapper };
}

function beforeUnloadPrevented() {
  const event = new Event('beforeunload', { cancelable: true });
  window.dispatchEvent(event);
  return event.defaultPrevented;
}

describe('combineGuards', () => {
  it('tells the app nothing when no screen has unsaved edits, and the one guard when one has', () => {
    const clean: LeaveGuard = { scope: 'new', dirty: false, save: saved };
    const form: LeaveGuard = { scope: 'forms', dirty: true, save: saved };
    expect(combineGuards([])).toBeNull();
    expect(combineGuards([clean])).toBeNull();
    expect(combineGuards([clean, form])).toBe(form);
  });

  it('with edits on the hidden intake flow and on a form, any move loses them and saving saves both, stopping at a failure', async () => {
    const order: string[] = [];
    const intake: LeaveGuard = { scope: 'new', dirty: true, save: async () => (order.push('new'), true) };
    const form: LeaveGuard = { scope: 'forms', dirty: true, save: async () => (order.push('forms'), false) };
    const both = combineGuards([intake, form])!;
    expect(both.scope).toBe('forms');
    expect(await both.save()).toBe(false);
    expect(order).toEqual(['new', 'forms']);
    const failsFirst = combineGuards([{ ...intake, save: async () => (order.push('new again'), false) }, form])!;
    expect(await failsFirst.save()).toBe(false);
    expect(order).toEqual(['new', 'forms', 'new again']);
  });
});

describe('useNavigationGuard', () => {
  it('two screens mounted at once: each keeps its own guard, and one unmounting does not clear the other', () => {
    const app = fakeApp();
    const intake = renderHook(({ dirty }) => useNavigationGuard('new', dirty, saved), { wrapper: app.wrapper, initialProps: { dirty: false } });
    const form = renderHook(({ dirty }) => useNavigationGuard('forms', dirty, saved), { wrapper: app.wrapper, initialProps: { dirty: true } });
    expect(app.state.guard?.scope).toBe('forms');
    // The intake flow renders again (with nothing unsaved): the form's guard stands.
    intake.rerender({ dirty: false });
    expect(app.state.guard?.scope).toBe('forms');
    form.unmount();
    expect(app.state.guard).toBeNull();
    intake.rerender({ dirty: true });
    expect(app.state.guard?.scope).toBe('new');
    intake.unmount();
    expect(app.state.guard).toBeNull();
  });

  it('a reload asks (the browser question) only while a mounted screen has unsaved edits', () => {
    const app = fakeApp();
    const hook = renderHook(({ dirty }) => useNavigationGuard('forms', dirty, saved), { wrapper: app.wrapper, initialProps: { dirty: false } });
    expect(beforeUnloadPrevented()).toBe(false);
    hook.rerender({ dirty: true });
    expect(hasUnsavedEdits()).toBe(true);
    expect(beforeUnloadPrevented()).toBe(true);
    hook.unmount();
    expect(hasUnsavedEdits()).toBe(false);
    expect(beforeUnloadPrevented()).toBe(false);
  });
});

describe('useFormLeaveGuard', () => {
  it('Back with nothing unsaved leaves at once; with edits it waits for the app question', () => {
    const app = fakeApp();
    app.state.hold = true;
    const back = vi.fn();
    const hook = renderHook(({ dirty }) => useFormLeaveGuard(dirty, saved), { wrapper: app.wrapper, initialProps: { dirty: false } });
    hook.result.current(back);
    expect(back).toHaveBeenCalledTimes(1);
    hook.rerender({ dirty: true });
    hook.result.current(back);
    expect(back).toHaveBeenCalledTimes(1);
    // Discard changes: the app runs the way out.
    app.state.held!();
    expect(back).toHaveBeenCalledTimes(2);
  });

  it('Save and leave from Back: the form saves (and leaves by its own save), and Back is not run again', async () => {
    const app = fakeApp();
    app.state.hold = true;
    const back = vi.fn();
    const save = vi.fn(saved);
    const hook = renderHook(() => useFormLeaveGuard(true, save), { wrapper: app.wrapper });
    hook.result.current(back);
    await act(async () => {
      expect(await app.state.guard!.save()).toBe(true);
    });
    app.state.held!();
    expect(save).toHaveBeenCalledTimes(1);
    expect(back).not.toHaveBeenCalled();
  });

  it('a save that fails keeps the form, and a later Discard still leaves', async () => {
    const app = fakeApp();
    app.state.hold = true;
    const back = vi.fn();
    const hook = renderHook(() => useFormLeaveGuard(true, async () => false), { wrapper: app.wrapper });
    await act(async () => {
      expect(await app.state.guard!.save()).toBe(false);
    });
    hook.result.current(back);
    app.state.held!();
    expect(back).toHaveBeenCalledTimes(1);
  });
});

describe('a form (the maker form)', () => {
  it('is guarded once something is typed, its Cancel asks first, and typing it back clears the guard', async () => {
    const app = fakeApp();
    app.state.hold = true;
    render(createElement(MakersManager, { onChanged: () => {} }), { wrapper: app.wrapper });
    fireEvent.click(await screen.findByRole('button', { name: '+ New manufacturer' }));
    expect(app.state.guard).toBeNull();
    const name = screen.getByPlaceholderText('e.g. Beckman Coulter');
    fireEvent.change(name, { target: { value: 'Zeta Lasers' } });
    expect(app.state.guard).toMatchObject({ scope: 'forms', dirty: true });
    expect(beforeUnloadPrevented()).toBe(true);

    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    // Still on the form: the app is asking.
    expect(screen.getByText('New manufacturer')).toBeTruthy();
    expect(app.state.held).not.toBeNull();

    fireEvent.change(name, { target: { value: '' } });
    expect(app.state.guard).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(await screen.findByRole('button', { name: '+ New manufacturer' })).toBeTruthy();
  });

  it('Save and leave saves through the form, which shows the list again', async () => {
    const app = fakeApp();
    app.state.hold = true;
    render(createElement(MakersManager, { onChanged: () => {} }), { wrapper: app.wrapper });
    fireEvent.click(await screen.findByRole('button', { name: '+ New manufacturer' }));
    fireEvent.change(screen.getByPlaceholderText('e.g. Beckman Coulter'), { target: { value: 'Zeta Lasers' } });
    await act(async () => {
      expect(await app.state.guard!.save()).toBe(true);
    });
    expect(await screen.findByRole('button', { name: '+ New manufacturer' })).toBeTruthy();
    expect(app.state.guard).toBeNull();
  });

  it('Save and leave with no name stays on the form and says why', async () => {
    const app = fakeApp();
    render(createElement(MakersManager, { onChanged: () => {} }), { wrapper: app.wrapper });
    fireEvent.click(await screen.findByRole('button', { name: '+ New manufacturer' }));
    fireEvent.change(screen.getByPlaceholderText('e.g. Beckman; Beckman Coulter Life Sciences'), { target: { value: 'Zeta' } });
    await act(async () => {
      expect(await app.state.guard!.save()).toBe(false);
    });
    expect(screen.getByText('Not saved: the manufacturer needs a name.')).toBeTruthy();
  });
});
