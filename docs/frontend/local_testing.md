1. Run 'npm run dev' to start the server and go to http://localhost:3000/ to view the page

## Component tests

From `frontend/`:

```sh
npm test                               # all of them, once
npm test -- tests/MatchCard.test.tsx   # one file
npx vitest                             # watch mode: re-runs on save
```

You should see `Test Files  4 passed` and `Tests  16 passed` (the counts grow with new tests). They run in jsdom, a browser stand-in, with [MSW](https://mswjs.io) answering the backend's requests, so they need no backend, database or `.env.local`. A request that no test handler answers fails the test with `[MSW] Error: intercepted a request without a matching request handler`, so nothing reaches a real server.

To add a test, put a `*.test.tsx` file in `tests/` and declare the responses it needs with ``server.use(http.get(`${API}/…`, () => HttpResponse.json(…)))``. `tests/server.ts` has helpers: `makeMatch()` for a made-up match, `signIn()` for a signed-in user. How they work: CODEBASE §11, "Frontend tests".

## Regenerating the API types

`frontend/types/api.ts` is generated from the backend's OpenAPI schema; don't edit it by hand. After any change to a backend route or to a schema in `backend/app/schemas.py`, from `frontend/`:

```sh
npm run gen:api
```

It runs `scripts/gen-api-types.sh`, which imports the backend with `.env` loading off, a throwaway SQLite URL and a dummy `SECRET_KEY` (no server, no database, no token), and writes the file. You should see `🚀 …/openapi.json → types/api.ts`. It needs the repo's `venv/` with `backend/requirements.txt` installed (or set `PYTHON` to another interpreter that has them).

Then `npx tsc --noEmit`: an API change that breaks a frontend call shows up there. Commit `types/api.ts` with the backend change; CI regenerates it and fails if the committed file differs.

The client that uses these types is `frontend/lib/api.ts` (CODEBASE §9, "API client and types"): call `api.GET('/matches', …)` and friends, not `fetch`.

## Changing the app icon

The tab icon is three files in `frontend/app/`: `favicon.ico` (16, 32 and 48 px), `icon.png` (192 px) and `apple-icon.png` (180 px, for an iPhone home screen), all built from one picture (#77). To change it, from `frontend/`:

```sh
node scripts/gen-icons.mjs ~/Downloads/new-picture.png              # default crop
node scripts/gen-icons.mjs ~/Downloads/new-picture.png 160 155 680  # left, top, size of the square to keep
```

It uses `sharp`, an optional dependency of Next.js that `npm ci` normally installs, so it needs no new package (if the import fails, run `npm install --no-save sharp@0.34` first; it changes neither `package.json` nor the lockfile). It prints `Wrote app/favicon.ico, app/icon.png and app/apple-icon.png`. The default crop fits the 1000×1214 headshot used now (its background is transparent: the square runs from just above the hair to just below the chin); for another picture, pass the square around the part to keep. `favicon.ico` and `icon.png` are cut to a circle, and `apple-icon.png` stays square on white (iOS fills transparency with black). Open `app/icon.png` to check the crop, then `npm run dev` and look at the tab (browsers cache icons: a hard refresh, or a new private window, shows the new one). The tab title is `metadata.title` in `app/layout.tsx`.
