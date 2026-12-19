import type { ReactNode } from 'react';

type Block = { kind: 'text'; lines: string[] } | { kind: 'table'; header: string[] | null; rows: string[][] };

const isTableLine = (line: string) => /^\s*\|.*\|\s*$/.test(line);
const isSeparator = (cells: string[]) => cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c));
const splitRow = (line: string) => line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim());

/** Splits the translated text into plain text and pipe tables ("| a | b |" lines, with or without a "|---|" line). */
export function parseTables(text: string): Block[] {
  const blocks: Block[] = [];
  let run: string[] = [];
  const flush = () => {
    if (!run.length) return;
    const rows = run.map(splitRow);
    const hasHeader = rows.length > 1 && isSeparator(rows[1]);
    const body = rows.filter((r, i) => !(hasHeader && i === 1) && !(isSeparator(r) && i > 0));
    blocks.push({ kind: 'table', header: hasHeader ? body[0] : null, rows: hasHeader ? body.slice(1) : body });
    run = [];
  };
  let textLines: string[] = [];
  const flushText = () => {
    if (textLines.length) blocks.push({ kind: 'text', lines: textLines });
    textLines = [];
  };
  for (const line of text.split('\n')) {
    if (isTableLine(line)) {
      flushText();
      run.push(line);
    } else {
      flush();
      textLines.push(line);
    }
  }
  flush();
  flushText();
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
