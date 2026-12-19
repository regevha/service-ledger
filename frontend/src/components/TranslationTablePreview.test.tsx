// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { TranslationTablePreview, parseTables } from './TranslationTablePreview';

afterEach(cleanup);

describe('TranslationTablePreview', () => {
  it('draws a pipe table with a separator line as a table with a header', () => {
    render(<TranslationTablePreview text={'Parts used\n| Part | Qty |\n|---|---|\n| Valve | 2 |\nDone'} />);
    expect(screen.getAllByRole('columnheader').map((c) => c.textContent)).toEqual(['Part', 'Qty']);
    expect(screen.getAllByRole('cell').map((c) => c.textContent)).toEqual(['Valve', '2']);
  });

  it('draws a table without a separator line as plain rows', () => {
    render(<TranslationTablePreview text={'| Valve | 2 |\n| Pump | 1 |'} />);
    expect(screen.queryAllByRole('columnheader')).toHaveLength(0);
    expect(screen.getAllByRole('row')).toHaveLength(2);
  });

  it('shows nothing when the text has no table', () => {
    const { container } = render(<TranslationTablePreview text={'Just a sentence | with one pipe'} />);
    expect(container.firstChild).toBeNull();
  });

  it('keeps text before and after a table', () => {
    const kinds = parseTables('a\n| x | y |\nb').map((b) => b.kind);
    expect(kinds).toEqual(['text', 'table', 'text']);
  });
});
