import { describe, expect, it } from 'vitest';

import { buildQuery, errorMessage } from './api';

describe('buildQuery', () => {
  it('skips empty values and encodes the rest', () => {
    expect(buildQuery({ topic: 'shipping', page: undefined, q: '', cursor: 'a b' })).toBe(
      '?topic=shipping&cursor=a+b',
    );
  });

  it('returns empty string when nothing remains', () => {
    expect(buildQuery({ topic: undefined })).toBe('');
  });
});

describe('errorMessage', () => {
  it('prefers field errors, then message, then fallback', () => {
    expect(errorMessage({ fields: { email: ['Invalid email'] }, message: 'Bad' }, 'Fallback')).toBe(
      'Invalid email',
    );
    expect(errorMessage({ message: 'Server said no' }, 'Fallback')).toBe('Server said no');
    expect(errorMessage({}, 'Fallback')).toBe('Fallback');
  });
});
