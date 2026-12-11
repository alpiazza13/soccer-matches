import { defineConfig } from 'vitest/config';

// Component tests (issue #16): jsdom stands in for the browser, MSW (tests/setup.ts) for the backend.
export default defineConfig({
  test: {
    environment: 'jsdom',
    include: ['tests/**/*.test.{ts,tsx}'],
    setupFiles: ['./tests/setup.ts'],
    // lib/api.ts reads this when it is first imported. A made-up address: MSW answers every request,
    // and any request without a handler fails the test, so nothing reaches a real server.
    env: { NEXT_PUBLIC_API_URL: 'http://localhost:8000' },
  },
});
