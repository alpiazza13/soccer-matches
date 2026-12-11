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

// The `detail` field of an error body (FastAPI's `{"detail": ...}`: a message string, or a list of
// validation errors for a 422), or undefined when the body has none. Typed `unknown` because the
// generated types only describe the 422 body, not the 400/401/404 ones the routes also return.
export function errorDetail(error: unknown): unknown {
  return error && typeof error === 'object' && 'detail' in error ? error.detail : undefined;
}
