#!/bin/sh
# Generates frontend/types/api.ts from the backend's OpenAPI schema (issue #13).
#
#   sh scripts/gen-api-types.sh       (or, from frontend/: npm run gen:api)
#
# Run it after any change to a route or a schema, and commit frontend/types/api.ts: CI regenerates
# it and fails if the committed file differs. It imports the app with .env loading off, a throwaway
# SQLite URL and a dummy signing key, so it starts no server and reaches no database or API.
# Python: $PYTHON if set, else the repo's venv/, else python3 (CI sets up its own).
# POSIX sh (npm runs it with sh, which is dash on CI's Ubuntu): no pipefail, no bashisms.
set -eu

root="$(cd "$(dirname "$0")/.." && pwd)"
if [ -n "${PYTHON:-}" ]; then
  python="$PYTHON"
elif [ -x "$root/venv/bin/python" ]; then
  python="$root/venv/bin/python"
else
  python=python3
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

(
  cd "$root/backend"
  PYTHON_DOTENV_DISABLED=1 DATABASE_URL=sqlite:// SECRET_KEY='test-only-not-a-secret-32-bytes!' \
    "$python" -c 'import json, sys; from app.main import app; json.dump(app.openapi(), sys.stdout, indent=2)' \
    > "$tmp/openapi.json"
)

# --default-non-nullable false: a field with a default is optional only if the schema says so. Request
# fields with defaults (POST /token's `scope`) stay optional; response fields are already marked
# required by the backend (RESPONSE_SCHEMA in backend/app/schemas.py).
cd "$root/frontend"
npx --no-install openapi-typescript "$tmp/openapi.json" --output types/api.ts --default-non-nullable false
