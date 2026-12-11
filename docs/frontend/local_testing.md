1. Run 'npm run dev' to start the server and go to http://localhost:3000/ to view the page

## Regenerating the API types

`frontend/types/api.ts` is generated from the backend's OpenAPI schema; don't edit it by hand. After any change to a backend route or to a schema in `backend/app/schemas.py`, from `frontend/`:

```sh
npm run gen:api
```

It runs `scripts/gen-api-types.sh`, which imports the backend with `.env` loading off, a throwaway SQLite URL and a dummy `SECRET_KEY` (no server, no database, no token), and writes the file. You should see `🚀 …/openapi.json → types/api.ts`. It needs the repo's `venv/` with `backend/requirements.txt` installed (or set `PYTHON` to another interpreter that has them).

Then `npx tsc --noEmit`: an API change that breaks a frontend call shows up there. Commit `types/api.ts` with the backend change; CI regenerates it and fails if the committed file differs.

The client that uses these types is `frontend/lib/api.ts` (CODEBASE §9, "API client and types"): call `api.GET('/matches', …)` and friends, not `fetch`.
