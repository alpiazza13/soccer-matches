1. Run 'npm run dev' to start the server and go to http://localhost:3000/ to view the page

## Component tests

From `frontend/`:

```sh
npm test                               # all of them, once
npm test -- tests/MatchCard.test.tsx   # one file
npx vitest                             # watch mode: re-runs on save
```

You should see `Test Files  4 passed` and `Tests  16 passed` (the counts grow with new tests). They run in jsdom, a browser stand-in, with [MSW](https://mswjs.io) answering the backend's requests, so they need no backend, database or `.env.local`. A request that no test handler answers fails the test with `[MSW] Error: intercepted a request without a matching request handler`, so nothing reaches a real server. They run in the `America/New_York` time zone (`TZ` in `vitest.config.mts`), so dates shown or sent in local time come out the same on every machine, CI (UTC) included: a test that writes an expected local time assumes New York.

To add a test, put a `*.test.tsx` file in `tests/` and declare the responses it needs with ``server.use(http.get(`${API}/…`, () => HttpResponse.json(…)))``. `tests/server.ts` has helpers: `makeMatch()` for a made-up match, `signIn()` for a signed-in user. How they work: CODEBASE §11, "Frontend tests".

## Checking local times in another time zone

Match cards show kick-off in the browser's time zone, and the From/To date filter uses the browser's local days (#80). In the UK in winter, local time and UTC are the same, so a mix-up between them doesn't show. To check in another zone without changing your Mac's clock, use Chrome's time-zone override:

1. Open the app, then DevTools (⌥⌘I) → ⋮ → More tools → **Sensors**.
2. Under **Location**, pick Tokyo (or choose "Other…" and set the time zone ID to `Asia/Tokyo`), then reload the page with DevTools still open.
3. A match at 20:00 UTC should show the next day at 5:00 AM. Set From and To to that next day: the match should be in the list, and not when they are set to its UTC day.

The override lasts only while DevTools is open in that tab.

## Regenerating the API types

`frontend/types/api.ts` is generated from the backend's OpenAPI schema; don't edit it by hand. After any change to a backend route or to a schema in `backend/app/schemas.py`, from `frontend/`:

```sh
npm run gen:api
```

It runs `scripts/gen-api-types.sh`, which imports the backend with `.env` loading off, a throwaway SQLite URL and a dummy `SECRET_KEY` (no server, no database, no token), and writes the file. You should see `🚀 …/openapi.json → types/api.ts`. It needs the repo's `venv/` with `backend/requirements.txt` installed (or set `PYTHON` to another interpreter that has them).

Then `npx tsc --noEmit`: an API change that breaks a frontend call shows up there. Commit `types/api.ts` with the backend change; CI regenerates it and fails if the committed file differs.

The client that uses these types is `frontend/lib/api.ts` (CODEBASE §9, "API client and types"): call `api.GET('/matches', …)` and friends, not `fetch`.

## The app icon

The app has no icon of its own. Each user uploads theirs with **Add Icon** in the account menu, the round button at the top right (crop it to a circle or square; it says **Change Icon** once they have one), and it shows only for them, on their browser tab and on both sides of the header on wide windows. **Reset Icon**, in the same menu, removes it. Without one, the tab shows the browser's generic page icon and the header shows no image. How it works: CODEBASE §9 (`TabIcon`, `AccountMenu`, `IconControls`); the backend routes and the `user_icons` table: §3 and §4. The tab title is `metadata.title` in `app/layout.tsx`.

To check it by hand: start the app (Docker Compose, or the dev servers), sign in, open the account menu and press Add Icon, pick a picture, drag and zoom, choose Circle or Square and Save. The tab and the two header images (window at least 1400px wide) change at once and stay after a reload. Upload another to replace it; Reset Icon, then sign out, and the tab goes back to the generic icon (browsers cache tab icons hard: a new private window shows the truth). To watch the database change at each step, see [the backend how-to](../backend/local_testing.md#run-the-whole-app-with-docker-compose).
