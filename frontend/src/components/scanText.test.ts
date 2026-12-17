import { expect, test } from 'vitest';
import type { PageWord, PageWords } from '../api';
import { findScanMatches, normalizeScanText } from './scanText';

function page(number: number, ...text: string[]): PageWords {
  const words: PageWord[] = text.map((word, index) => ({
    text: word, x: .1 + index * .1, y: .1, w: .08, h: .04, line: 1,
  }));
  return { page: number, has_text: Boolean(words.length), words };
}

test('finds substrings and phrases in page order with their original boxes', () => {
  const first = page(1, 'Service', 'Report', 'Service');
  const second = page(2, 'service', 'REPORT');
  expect(findScanMatches([first, second], normalizeScanText('Service   reP'))).toEqual([
    { page: 1, words: first.words.slice(0, 2) },
    { page: 2, words: second.words },
  ]);
  expect(findScanMatches([first, second], 'serv').map(match => match.page)).toEqual([1, 1, 2]);
});

test('matches Hebrew with or without niqqud and bidirectional format marks', () => {
  const first = page(1, 'דּוּחַ', '\u200fשירות');
  expect(findScanMatches([first], normalizeScanText('דוח שֵׁירוּת'))).toEqual([
    { page: 1, words: first.words },
  ]);
});

test('ignores blank inputs and does not join phrases across page boundaries', () => {
  const pages = [page(1, 'Service'), page(2, 'Report'), page(3)];
  expect(findScanMatches(pages, normalizeScanText('  '))).toEqual([]);
  expect(findScanMatches(pages, 'service report')).toEqual([]);
});
