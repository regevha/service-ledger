import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { FieldControl } from '../FieldEditor';
import { FieldStatus } from './FieldStatus';

describe('review field status', () => {
  it('puts the rounded percentage and attention status in the disclosure summary', () => {
    const markup = renderToStaticMarkup(createElement(FieldStatus, {
      name: 'Labor hours',
      confidence: 0.637,
      flagged: true,
      checked: false,
      notes: 'Enter the total time spent on site.',
    }));
    const [summary, detail] = markup.split('</summary>');
    expect(summary).toContain('64%');
    expect(summary).toContain('Needs review');
    expect(summary).toContain('details for Labor hours');
    expect(summary).not.toContain('Enter the total time');
    expect(detail).toContain('Enter the total time');
  });

  it('omits a percentage for placeholder fields, including after checking', () => {
    const markup = renderToStaticMarkup(createElement(FieldStatus, {
      name: 'Service date',
      label: 'Placeholder',
      confidence: 0.9,
      flagged: false,
      checked: true,
    }));
    expect(markup).toContain('Checked');
    expect(markup).toContain('placeholder value');
    expect(markup).not.toContain('90%');
  });
});

describe('components replaced', () => {
  it('offers an add action when there are no replacements', () => {
    const markup = renderToStaticMarkup(createElement(FieldControl, {
      field: { name: 'components_replaced', type: 'object[]', unit: null, notes: null },
      value: [],
      onChange: () => undefined,
    }));
    expect(markup).toContain('No components replaced');
    expect(markup).toContain('Add component');
  });
});
