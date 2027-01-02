import type { EmailIntakeStatus } from '../api/emailIntake';

/** What a card says under its name: a live status where one of Admin's own endpoints gives it. */
export type CardStatus = { text: string; attention: boolean };

/** Email intake's card status (issue #627 is why a stopped check stands out). */
export function emailCardStatus(status: EmailIntakeStatus | null, held: number | null): CardStatus[] {
  if (!status) return [];
  if (!status.enabled) return [{ text: 'Off', attention: false }];
  const out: CardStatus[] = [];
  if (status.mailbox_setup === 'required') out.push({ text: 'Mailbox setup needed', attention: true });
  const automatic = {
    off: { text: 'Automatic checks off', attention: false },
    never_run: { text: 'No automatic check yet', attention: false },
    healthy: { text: 'Automatic checks working', attention: false },
    failing: { text: 'Automatic checks failing', attention: true },
    stale: { text: 'No recent automatic check', attention: true },
  }[status.automatic_status];
  out.push(automatic);
  if (held) out.push({ text: `${held} ${held === 1 ? 'file' : 'files'} to check`, attention: true });
  return out;
}

/** Cards that need attention come first in their section; the rest keep the menu's order. */
export function attentionFirst<T extends { attention: boolean }>(cards: T[]): T[] {
  return [...cards.filter((c) => c.attention), ...cards.filter((c) => !c.attention)];
}

