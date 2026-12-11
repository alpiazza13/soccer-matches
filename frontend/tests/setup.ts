import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterAll, afterEach } from 'vitest';
import { server } from './server';

// Started here, at import time, not in beforeAll: lib/api.ts's openapi-fetch client keeps the
// `fetch` it finds when the module loads, and the test files import it before beforeAll runs.
// Started later, MSW would patch a `fetch` the client never calls, and requests would go to the
// network. Any request without a handler fails the test instead of reaching the network.
server.listen({ onUnhandledFrame: 'error' });

afterEach(() => {
  cleanup();
  server.resetHandlers();
  localStorage.clear();
});
afterAll(() => server.close());
