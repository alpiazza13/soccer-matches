1. Run 'npm run dev' to start the server and go to http://localhost:3000/ to view the page

## Component tests

From `frontend/`:

```sh
npm test                               # all of them, once
npm test -- tests/MatchCard.test.tsx   # one file
npx vitest                             # watch mode: re-runs on save
```

You should see `Test Files  4 passed` and `Tests  15 passed` (the counts grow with new tests). They run in jsdom, a browser stand-in, with [MSW](https://mswjs.io) answering the backend's requests, so they need no backend, database or `.env.local`. A request that no test handler answers fails the test with `[MSW] Error: intercepted a request without a matching request handler`, so nothing reaches a real server.

To add a test, put a `*.test.tsx` file in `tests/` and declare the responses it needs with ``server.use(http.get(`${API}/…`, () => HttpResponse.json(…)))``. `tests/server.ts` has helpers: `makeMatch()` for a made-up match, `signIn()` for a signed-in user. How they work: CODEBASE §11, "Frontend tests".

## Regenerating the API types

`frontend/types/api.ts` is generated from the backend's OpenAPI schema; don't edit it by hand. After any change to a backend route or to a schema in `backend/app/schemas.py`, from `frontend/`:

```sh
npm run gen:api
```

It runs `scripts/gen-api-types.sh`, which imports the backend with `.env` loading off, a throwaway SQLite URL and a dummy `SECRET_KEY` (no server, no database, no token), and writes the file. You should see `🚀 …/openapi.json → types/api.ts`. It needs the repo's `venv/` with `backend/requirements.txt` installed (or set `PYTHON` to another interpreter that has them).

Then `npx tsc --noEmit`: an API change that breaks a frontend call shows up there. Commit `types/api.ts` with the backend change; CI regenerates it and fails if the committed file differs.

The client that uses these types is `frontend/lib/api.ts` (CODEBASE §9, "API client and types"): call `api.GET('/matches', …)` and friends, not `fetch`.
