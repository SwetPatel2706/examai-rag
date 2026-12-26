import { describe, expect, it } from 'vitest';
import { formatLocator } from './format';

describe('formatLocator', () => {
  it('names a single place or a range', () => {
    expect(formatLocator({ type: 'page', value: 3 })).toBe('Page 3');
    expect(formatLocator({ type: 'slide', value: 3, end: 4 })).toBe('Slides 3–4');
  });
});
