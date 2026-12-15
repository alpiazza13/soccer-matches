import { defineConfig } from 'vitest/config';

// Component tests (issue #16): jsdom stands in for the browser, MSW (tests/setup.ts) for the backend.
export default defineConfig({
  test: {
    environment: 'jsdom',
    include: ['tests/**/*.test.{ts,tsx}'],
    setupFiles: ['./tests/setup.ts'],
    // lib/api.ts reads this when it is first imported. A made-up address: MSW answers every request,
    // and any request without a handler fails the test, so nothing reaches a real server.
    // TZ: a fixed zone that isn't UTC (CI's), so the date filter's local days are really tested
    // (#80): in New York, midnight on 6 Dec is 2026-12-06T05:00:00.000Z.
    env: { NEXT_PUBLIC_API_URL: 'http://localhost:8000', TZ: 'America/New_York' },
  },
});
