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

## Changing the app icon

The app icon is three files in `frontend/app/`, all built from one picture (#77): `favicon.ico` (16, 32 and 48 px) and `icon.png` (192 px) for the browser tab, and `apple-icon.png` (180 px) for an iPhone home screen. The two big heads on either side of the page header are `icon.png` too, so they change with it. The tab title is `metadata.title` in `app/layout.tsx`.

It's a code change like any other: make it on a branch in a worktree, and it goes live when the PR is merged (Amplify).

1. Pick the picture. A head cut out on a transparent background (like the current one) works best; the script cuts `favicon.ico` and `icon.png` to a circle, and puts `apple-icon.png` on white (iOS fills transparency with black).
2. From `frontend/`, build the icons from the square of the picture to keep, given as its left edge, top edge and size, in the picture's own pixels:

   ```sh
   node scripts/gen-icons.mjs ~/Downloads/new-picture.png 160 155 680   # left, top, size
   ```

   It prints `Wrote app/favicon.ico, app/icon.png and app/apple-icon.png`. With no numbers it uses `160 155 680`, which fits the current 1000×1214 headshot.
3. Open `app/icon.png` and check the crop. For a head, the square should run from just above the hair to just below the chin, centred on the face: a bigger top moves the square down, a bigger size makes it reach further down and right, and the left moves it sideways. If the chin is cut off, increase the size (or the top, if there's space above the hair); if there's space above the hair, increase the top (and the size, if the chin then gets cut); if the face is off-centre, change the left. Re-run step 2 until it looks right. To find a starting point, open the picture in Preview and use Tools → Show Inspector for its size in pixels, then estimate where the hair and chin are.
4. `npm run dev`, then look at the tab and the header in a new private window (browsers cache icons hard; a hard refresh may not be enough).
5. Commit the three files in `app/` (and nothing else: the script doesn't change any other file).

The script uses `sharp`, an optional dependency of Next.js that `npm ci` normally installs, so it needs no new package. If the import fails, run `npm install --no-save sharp@0.34` first; it changes neither `package.json` nor the lockfile.

An agent session can do steps 2–3 for you: it can measure the picture and show crops side by side to choose from.
