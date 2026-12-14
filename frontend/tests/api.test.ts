import { describe, expect, it } from 'vitest';
import { errorDetail } from '../lib/api';

describe('errorDetail', () => {
  it("returns the backend's message", () => {
    expect(errorDetail({ detail: 'Please enter a valid email address.' })).toBe(
      'Please enter a valid email address.',
    );
  });

  it('returns undefined for a detail that is not a string', () => {
    // FastAPI's default 422 shape, which the backend no longer sends (#47).
    expect(errorDetail({ detail: [{ loc: ['body', 'email'], msg: 'bad', type: 'x' }] })).toBeUndefined();
  });

  it('returns undefined for a body without detail', () => {
    expect(errorDetail({ message: 'nope' })).toBeUndefined();
    expect(errorDetail({})).toBeUndefined();
  });

  it('returns undefined for a body that is not an object', () => {
    // openapi-fetch gives the text when the body isn't JSON (a 500's plain text, a gateway's HTML).
    expect(errorDetail('Internal Server Error')).toBeUndefined();
    expect(errorDetail(undefined)).toBeUndefined();
    expect(errorDetail(null)).toBeUndefined();
  });
});
