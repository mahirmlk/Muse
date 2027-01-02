import { describe, expect, it } from 'vitest';

import { buildQuery, errorMessage, isJobDone, isJobFailed } from './api';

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

describe('job status helpers', () => {
  it('recognises the worker terminal statuses', () => {
    expect(isJobDone('done')).toBe(true);
    expect(isJobDone('succeeded')).toBe(true);
    expect(isJobDone('pending')).toBe(false);
    expect(isJobDone('claimed')).toBe(false);
    expect(isJobFailed('failed')).toBe(true);
    expect(isJobFailed('cancelled')).toBe(true);
    expect(isJobFailed('done')).toBe(false);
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
