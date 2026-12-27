// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render } from '@testing-library/react';
import { FileName } from './SourceLine';

afterEach(cleanup);

describe('FileName', () => {
  it('keeps the extension last and pinned left-to-right after a Hebrew name', () => {
    const { container } = render(<FileName name="דוח שירות test.pdf" />);
    const root = container.querySelector('.file-name') as HTMLElement;
    expect(root.getAttribute('dir')).toBe('ltr');
    expect(root.textContent).toBe('דוח שירות test.pdf');
    expect(root.querySelector('bdi')?.textContent).toBe('דוח שירות test');
    expect(root.lastElementChild?.textContent).toBe('.pdf');
  });

  it('shows a name without an extension as is', () => {
    const { container } = render(<FileName name="report" />);
    expect(container.textContent).toBe('report');
  });
});
