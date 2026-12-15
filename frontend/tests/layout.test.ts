import { describe, expect, it, vi } from 'vitest';

// next/font/google only works inside Next.js's compiler; the layout just needs a class name from it.
vi.mock('next/font/google', () => ({
  Geist: () => ({ variable: 'font-geist-sans' }),
  Geist_Mono: () => ({ variable: 'font-geist-mono' }),
}));

describe('root layout metadata', () => {
  it("names the browser tab after the app (#77)", async () => {
    const { metadata } = await import('../app/layout');
    expect(metadata.title).toBe('Matches Queue');
    expect(metadata.description).not.toMatch(/create next app/i);
  });
});
