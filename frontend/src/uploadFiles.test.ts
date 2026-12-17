import { describe, expect, it } from 'vitest';
import { chooseIntakeRoute, isHtmlFile, isPhoto } from './uploadFiles';

const pdf = { name: 'form.pdf', type: 'application/pdf' };
const photo = { name: 'scan.jpg', type: 'image/jpeg' };
const html = { name: 'form.HTM', type: '' };

describe('upload selection', () => {
  it.each([pdf, photo, html, { name: 'doc.html', type: 'text/html' }])('accepts $name', file => {
    expect(chooseIntakeRoute([file]).kind).toBe('single');
  });
  it('keeps PDFs separate unless the user arranges pages', () => {
    expect(chooseIntakeRoute([pdf, { name: 'OTHER.PDF', type: '' }]).kind).toBe('batch');
  });
  it('offers grouping for photos, including mixed selections', () => {
    expect(chooseIntakeRoute([photo, photo]).kind).toBe('group');
    expect(chooseIntakeRoute([pdf, photo, pdf]).kind).toBe('group');
  });
  it('never sends an HTML report to the photo combiner', () => {
    expect(isHtmlFile(html)).toBe(true);
    expect(isPhoto(html)).toBe(false);
    for (const second of [html, photo, pdf]) expect(chooseIntakeRoute([html, second]).kind).toBe('problem');
  });
  it('rejects empty or invalid selections', () => {
    expect(chooseIntakeRoute([]).kind).toBe('problem');
    expect(chooseIntakeRoute([pdf, { name: 'notes.txt', type: 'text/plain' }]).kind).toBe('problem');
  });
  it('takes one HTML report, on its own', () => {
    expect(chooseIntakeRoute([{ name: 'report.html', type: 'text/html' }]).kind).toBe('single');
    // A dropped file with no type is told apart by its extension.
    expect(chooseIntakeRoute([{ name: 'report.HTM', type: '' }]).kind).toBe('single');
  });
  it('refuses an HTML report together with other files', () => {
    const html = { name: 'report.html', type: 'text/html' };
    for (const files of [[html, html], [html, pdf], [html, photo]]) {
      const r = chooseIntakeRoute(files);
      expect(r.kind === 'problem' && r.message).toContain('one HTML report at a time');
    }
  });
});
