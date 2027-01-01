import { createContext, useCallback, useContext, useEffect, useRef } from 'react';

/**
 * What the screen on show tells the app about itself, so that leaving it can ask first when there are
 * edits that leaving would lose. `scope` says which tab owns the screen: the intake flow ('new') survives
 * a move to its own tab; a saved report ('reports') and a form ('forms': a template, an instrument, a
 * model, a maker, a place, a field alias group) do not survive any move.
 */
export interface LeaveGuard {
  scope: 'new' | 'reports' | 'forms';
  /** There are edits that leaving would lose. */
  dirty: boolean;
  /** Save them. Resolves true when saved, false when saving failed (the screen shows why). */
  save: () => Promise<boolean>;
}

export interface NavigationGuardApi {
  setGuard: (guard: LeaveGuard | null) => void;
  /** Run `leave` now, or once the person has chosen when the screen on show has unsaved edits. */
  confirmLeave: (leave: () => void, message?: string) => void;
}

// With no provider (a screen rendered on its own) nothing is guarded and leaving just happens.
export const NavigationGuardContext = createContext<NavigationGuardApi>({
  setGuard: () => {},
  confirmLeave: (leave) => leave(),
});

/**
 * What the app is told when more than one screen is mounted with a guard (the intake flow stays mounted,
 * hidden, while the Templates tab builds a template for it): nothing when no edits would be lost, the one
 * guard with edits, or one that stands for all of them. That one counts as losing its edits on any move
 * when any of them does, and saving it saves each in turn, stopping at the first that fails.
 */
export function combineGuards(guards: LeaveGuard[]): LeaveGuard | null {
  const dirty = guards.filter((g) => g.dirty);
  if (dirty.length === 0) return null;
  if (dirty.length === 1) return dirty[0];
  return {
    scope: dirty.find((g) => g.scope !== 'new')?.scope ?? 'new',
    dirty: true,
    save: async () => {
      for (const g of dirty) {
        if (!(await g.save())) return false;
      }
      return true;
    },
  };
}

interface Registration {
  api: NavigationGuardApi;
  guard: LeaveGuard | null;
}

// Every mounted screen with a guard, in the order they were mounted.
const registrations: Registration[] = [];

function publish(api: NavigationGuardApi) {
  api.setGuard(combineGuards(registrations.filter((r) => r.api === api && r.guard).map((r) => r.guard!)));
}

/** True while any mounted screen has edits that leaving would lose. */
export function hasUnsavedEdits() {
  return registrations.some((r) => r.guard?.dirty === true);
}

// A reload, closing the tab or typing another address: the browser asks with its own words.
function onBeforeUnload(event: BeforeUnloadEvent) {
  if (!hasUnsavedEdits()) return;
  event.preventDefault();
  // Older browsers ask only when returnValue is set.
  event.returnValue = '';
}

function register(r: Registration) {
  if (registrations.length === 0) window.addEventListener('beforeunload', onBeforeUnload);
  registrations.push(r);
}

function unregister(r: Registration) {
  const i = registrations.indexOf(r);
  if (i >= 0) registrations.splice(i, 1);
  if (registrations.length === 0) window.removeEventListener('beforeunload', onBeforeUnload);
}

/** Register the screen's unsaved-edit state with the app for as long as it is mounted. */
export function useNavigationGuard(scope: LeaveGuard['scope'], dirty: boolean, save: () => Promise<boolean>) {
  const api = useContext(NavigationGuardContext);
  const mine = useRef<Registration | null>(null);
  useEffect(() => {
    const r: Registration = { api, guard: null };
    mine.current = r;
    register(r);
    return () => {
      unregister(r);
      if (mine.current === r) mine.current = null;
      publish(api);
    };
  }, [api]);
  // Every render: `save` closes over the screen as it is now.
  useEffect(() => {
    const r = mine.current;
    if (!r) return;
    r.guard = { scope, dirty, save };
    publish(r.api);
  });
}

/** For a screen's own ways out (Back, Open that report): asks first only when there are unsaved edits. */
export function useConfirmLeave() {
  return useContext(NavigationGuardContext).confirmLeave;
}

/**
 * For a form: registers its unsaved edits (scope 'forms': any move loses them) and returns the way to run
 * the form's own Back and Cancel, which asks first. `save` is the form's own save; it resolves false, with
 * the reason on the form, when the form cannot be saved as it is.
 */
export function useFormLeaveGuard(dirty: boolean, save: () => Promise<boolean>) {
  const confirmLeave = useConfirmLeave();
  // "Save and leave" from Back or Cancel: the form's save has already left the form, so its way out is
  // not run a second time.
  const saved = useRef(false);
  useNavigationGuard('forms', dirty, async () => {
    const ok = await save();
    if (ok) saved.current = true;
    return ok;
  });
  return useCallback(
    (leave: () => void) =>
      confirmLeave(() => {
        if (!saved.current) leave();
      }),
    [confirmLeave]
  );
}
