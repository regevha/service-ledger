import type { PageWord, PageWords } from '../api';

export interface ScanMatch {
  page: number;
  words: PageWord[];
}

export function normalizeScanText(text: string): string {
  return text.normalize('NFKD').toLowerCase()
    .replace(/[\p{M}\u200e\u200f\u202a-\u202e\u2066-\u2069]/gu, '')
    .replace(/\s+/g, ' ').trim();
}

/** Match PDF text in extraction order, retaining the boxes the match overlaps. */
export function findScanMatches(pages: PageWords[], query: string): ScanMatch[] {
  if (!query) return [];
  return pages.flatMap(({ page, words }) => {
    let text = '';
    const spans = words.flatMap((word) => {
      const normalized = normalizeScanText(word.text);
      if (!normalized) return [];
      if (text) text += ' ';
      const start = text.length;
      text += normalized;
      return [{ word, start, end: text.length }];
    });

    const matches: ScanMatch[] = [];
    let firstWord = 0;
    for (let start = text.indexOf(query); start !== -1; start = text.indexOf(query, start + query.length)) {
      while (spans[firstWord].end <= start) firstWord++;
      const matchedWords: PageWord[] = [];
      for (let i = firstWord; i < spans.length && spans[i].start < start + query.length; i++) {
        matchedWords.push(spans[i].word);
      }
      matches.push({ page, words: matchedWords });
    }
    return matches;
  });
}
