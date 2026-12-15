import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import type { Match } from '../types/matches';

// The backend's base URL in tests (vitest.config.mts sets NEXT_PUBLIC_API_URL to it).
export const API = 'http://localhost:8000';

// No default handlers: each test declares the backend responses it expects with server.use().
export const server = setupServer();

// A made-up match in the shape GET /matches returns. Override any field per test.
export function makeMatch(overrides: Partial<Match> = {}): Match {
  return {
    external_id: 1001,
    utc_date: '2026-12-06T15:00:00Z',
    status: 'FINISHED',
    home_team: { external_id: 1, name: 'Northbridge FC', short_name: 'Northbridge', tla: 'NOR' },
    away_team: { external_id: 2, name: 'Eastfield United', short_name: 'Eastfield', tla: 'EAS' },
    competition: { external_id: 2021, name: 'Example League', code: 'EXL' },
    score: { winner: 'HOME_TEAM', duration: 'REGULAR', fullTime: { home: 2, away: 1 }, halfTime: null },
    is_done: false,
    ...overrides,
  };
}

export const TOKEN = 'test-token';

// A made-up icon as GET /users/me/icon returns it (the PNG signature, enough for a src).
export const ICON_URL = 'data:image/png;base64,iVBORw0KGgo=';

// A signed-in user: the token UserProvider finds in localStorage on mount, and the profile
// GET /users/me returns for it (any other token gets a 401, like an expired one). With `icon`,
// the profile says the user has one and GET /users/me/icon returns it.
export function signIn(profile: { hide_scores?: boolean; email?: string; icon?: string } = {}) {
  localStorage.setItem('soccer_access_token', TOKEN);
  const unauthorized = () =>
    HttpResponse.json({ detail: 'Could not validate credentials' }, { status: 401 });
  const signedIn = (request: Request) => request.headers.get('Authorization') === `Bearer ${TOKEN}`;
  server.use(
    http.get(`${API}/users/me`, ({ request }) =>
      signedIn(request)
        ? HttpResponse.json({
            id: 1,
            email: profile.email ?? 'fan@example.com',
            hide_scores: profile.hide_scores ?? false,
            has_custom_icon: profile.icon !== undefined,
          })
        : unauthorized(),
    ),
    http.get(`${API}/users/me/icon`, ({ request }) => {
      if (!signedIn(request)) return unauthorized();
      return profile.icon
        ? HttpResponse.json({ data_url: profile.icon })
        : HttpResponse.json({ detail: 'No icon uploaded' }, { status: 404 });
    }),
  );
}
