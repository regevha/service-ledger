// @vitest-environment jsdom
// SL-198 (issue #558): "Translate again" and "Include page N" no longer throw the person's corrections away.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { TranslationReview } from './TranslationReview';
import type { Translation } from '../api';

afterEach(cleanup);
// The kept corrections live for the whole page, so each test uses a document of its own.
let doc = 0;
beforeEach(() => {
  doc += 1;
});

function translation(over: Partial<Translation> = {}): Translation {
  return {
    id: 'tr-1',
    attachment_id: `att-${doc}`,
    status: 'ready',
    source_language: 'he',
    hebrew_share: 0.8,
    model_text: 'Replaced the pump.',
    accepted_text: null,
    ignored_pages: [{ page: 3, reason: 'QC printout' }],
    included_pages: [],
    identifier_check: {},
    notes: [],
    reader: 'stub',
    model: null,
    created_at: '2026-12-01T09:00:00Z',
    accepted_at: null,
    ...over,
  } as Translation;
}

function show(t: Translation) {
  const onTranslateAgain = vi.fn();
  const view = render(
    <TranslationReview key={t.id} translation={t} originalUrl="about:blank" busy={false} onAccept={vi.fn()} onDiscard={vi.fn()} onTranslateAgain={onTranslateAgain} />
  );
  return { onTranslateAgain, view };
}

const box = () => screen.getByLabelText('English translation') as HTMLTextAreaElement;

describe('TranslationReview undo (SL-198)', () => {
  it('Translate again keeps the corrections, and the new translation offers Undo that brings them back', () => {
    const first = show(translation());
    fireEvent.change(box(), { target: { value: 'Replaced the pump and the valve.' } });
    fireEvent.click(screen.getByText('Translate again'));
    expect(first.onTranslateAgain).toHaveBeenCalledWith([]);
    first.view.unmount();

    show(translation({ id: 'tr-2', model_text: 'Pump replaced.' }));
    expect(box().value).toBe('Pump replaced.');
    expect(screen.getByTestId('translation-replaced').textContent).toMatch(/Your corrections were replaced/);
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(box().value).toBe('Replaced the pump and the valve.');
    expect(screen.getByTestId('translation-replaced').textContent).toMatch(/Your corrected text is back/);
  });

  it('after Undo, the new translation can be brought back too, so nothing is lost', () => {
    const first = show(translation());
    fireEvent.change(box(), { target: { value: 'My fix.' } });
    fireEvent.click(screen.getByText('Translate again'));
    first.view.unmount();
    show(translation({ id: 'tr-2', model_text: 'New text.' }));
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    fireEvent.click(screen.getByRole('button', { name: 'Use the new translation' }));
    expect(box().value).toBe('New text.');
    expect(screen.getByRole('button', { name: 'Undo' })).toBeTruthy();
  });

  it('Include page keeps the corrections too, and says that Undo leaves the new page out', () => {
    const first = show(translation());
    fireEvent.change(box(), { target: { value: 'My fix.' } });
    fireEvent.click(screen.getByText('Include page 3'));
    expect(first.onTranslateAgain).toHaveBeenCalledWith([3]);
    first.view.unmount();
    show(translation({ id: 'tr-2', model_text: 'New text with page 3.', ignored_pages: [], included_pages: [3] }));
    expect(screen.getByTestId('translation-replaced').textContent).toMatch(/without the pages you just included/);
  });

  it('with no corrections there is nothing to undo', () => {
    const first = show(translation());
    fireEvent.click(screen.getByText('Translate again'));
    first.view.unmount();
    show(translation({ id: 'tr-2', model_text: 'New text.' }));
    expect(screen.queryByTestId('translation-replaced')).toBeNull();
  });

  it('a second Translate again without new edits still keeps the first corrections', () => {
    const first = show(translation());
    fireEvent.change(box(), { target: { value: 'My fix.' } });
    fireEvent.click(screen.getByText('Translate again'));
    first.view.unmount();
    const second = show(translation({ id: 'tr-2', model_text: 'Second.' }));
    fireEvent.click(screen.getByText('Translate again'));
    second.view.unmount();
    show(translation({ id: 'tr-3', model_text: 'Third.' }));
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(box().value).toBe('My fix.');
  });

  it('another document does not see these corrections', () => {
    const first = show(translation());
    fireEvent.change(box(), { target: { value: 'My fix.' } });
    fireEvent.click(screen.getByText('Translate again'));
    first.view.unmount();
    show(translation({ id: 'tr-9', attachment_id: `other-${doc}`, model_text: 'Other document.' }));
    expect(screen.queryByTestId('translation-replaced')).toBeNull();
  });

  it('the same translation shown again (a failed retry) does not claim it was replaced, and keeps the corrections for the next one', () => {
    const first = show(translation());
    fireEvent.change(box(), { target: { value: 'My fix.' } });
    fireEvent.click(screen.getByText('Translate again'));
    first.view.unmount();
    const again = show(translation());
    expect(screen.queryByTestId('translation-replaced')).toBeNull();
    again.view.unmount();
    show(translation({ id: 'tr-2', model_text: 'New text.' }));
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(box().value).toBe('My fix.');
  });
});
