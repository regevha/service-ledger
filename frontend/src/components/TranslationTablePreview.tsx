import type { ReactNode } from 'react';

type Block = { kind: 'text'; lines: string[] } | { kind: 'table'; header: string[] | null; rows: string[][] };

const isOuterPipeLine = (line: string) => /^\s*\|.*\|\s*$/.test(line);
// The translation prompt asks for rows like "Part | Qty" (no outer pipes), so a line with " | " can be a row too.
const isRowLike = (line: string) => isOuterPipeLine(line) || line.includes(' | ');
const isSeparator = (cells: string[]) => cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c));
const splitRow = (line: string) => {
  const t = line.trim();
  return (isOuterPipeLine(t) ? t.replace(/^\|/, '').replace(/\|$/, '') : t).split('|').map((c) => c.trim());
};

/**
 * Splits the translated text into plain text and pipe tables. A run of lines with outer pipes ("| a | b |") is a table;
 * a run of lines without them only counts when it has 2 or more lines of the same cell count, so a sentence with a
 * pipe in it stays text. A "|---|" line under the first row makes that row the header.
 */
export function parseTables(text: string): Block[] {
  const blocks: Block[] = [];
  const addText = (lines: string[]) => {
    const last = blocks[blocks.length - 1];
    if (last?.kind === 'text') last.lines.push(...lines);
    else blocks.push({ kind: 'text', lines: [...lines] });
  };
  let run: string[] = [];
  const flush = () => {
    if (!run.length) return;
    const rows = run.map(splitRow);
    const outer = run.every(isOuterPipeLine);
    const sameWidth = rows.every((r) => r.length === rows[0].length && r.length >= 2);
    if (!outer && !(run.length >= 2 && sameWidth)) {
      addText(run);
    } else {
      const hasHeader = rows.length > 1 && isSeparator(rows[1]);
      const body = rows.filter((r, i) => !(hasHeader && i === 1) && !(isSeparator(r) && i > 0));
      blocks.push({ kind: 'table', header: hasHeader ? body[0] : null, rows: hasHeader ? body.slice(1) : body });
    }
    run = [];
  };
  for (const line of text.split('\n')) {
    if (isRowLike(line)) {
      run.push(line);
    } else {
      flush();
      addText([line]);
    }
  }
  flush();
  return blocks;
}

/** A read-only preview of the translation with its tables drawn as real tables. Shown only when the text has a table. */
export function TranslationTablePreview({ text }: { text: string }): ReactNode {
  const blocks = parseTables(text);
  if (!blocks.some((b) => b.kind === 'table')) return null;
  return (
    <div className="translation-preview" data-testid="translation-preview" dir="ltr">
      <div className="clabel">Preview with tables</div>
      {blocks.map((b, i) =>
        b.kind === 'text' ? (
          b.lines.some((l) => l.trim()) ? <p key={i}>{b.lines.join('\n')}</p> : null
        ) : (
          <div className="translation-preview-table" key={i} tabIndex={0} role="region" aria-label="Table in the translation">
            <table>
              {b.header && (
                <thead>
                  <tr>{b.header.map((c, j) => <th key={j} scope="col">{c}</th>)}</tr>
                </thead>
              )}
              <tbody>
                {b.rows.map((r, j) => <tr key={j}>{r.map((c, k) => <td key={k}>{c}</td>)}</tr>)}
              </tbody>
            </table>
          </div>
        ),
      )}
    </div>
  );
}
