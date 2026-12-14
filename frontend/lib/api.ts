import createClient from 'openapi-fetch';
import type { paths } from '../types/api';

// Typed client for the backend. Paths, parameters, bodies and responses come from the generated
// types/api.ts (npm run gen:api), so a call that doesn't match the API is a tsc error.
// Each call returns { data, error, response }: `data` on a 2xx, `error` (the parsed body) otherwise.
// A network failure still throws, as fetch does.
export const api = createClient<paths>({ baseUrl: process.env.NEXT_PUBLIC_API_URL });

// The bearer header for routes that need the user's JWT. Passed per call, so public calls
// (/token, POST /users, sync status) never send a token.
export function authHeader(token: string) {
  return { Authorization: `Bearer ${token}` };
}

// The `detail` message of an error body (`{"detail": "Email already registered"}`), or undefined when
// there isn't one. Every error the backend sends on purpose is `{ detail: string }`, a 422 included,
// and the generated types say so (#47). It still checks at runtime: an error the schema doesn't
// document (an unhandled 500's plain text, a gateway's HTML 502) has no string `detail`.
export function errorDetail(error: unknown): string | undefined {
  if (error && typeof error === 'object' && 'detail' in error && typeof error.detail === 'string') {
    return error.detail;
  }
  return undefined;
}
