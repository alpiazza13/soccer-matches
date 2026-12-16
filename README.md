# Matches Queue
Full-stack web app built with FastAPI, React (Next.js), Postgres, and AWS - live at http://www.matchesqueue.com. I use it as a to-do list to keep track of which soccer matches I've already watched highlights for.
Fetches data from the free tier of https://www.football-data.org/, which includes the top 5 European leagues, Champions League, and major international tournaments.

## Tech stack
- **Frontend:** Next.js (App Router), React, TypeScript, Tailwind CSS; a typed API client generated from the backend's OpenAPI schema (openapi-typescript, openapi-fetch).
- **Backend:** Python 3.13, FastAPI, Pydantic v2, SQLAlchemy 2.0; JWT auth (PyJWT) with Argon2 password hashing (pwdlib) and login brute-force protection.
- **Database:** PostgreSQL on Supabase; Alembic migrations.
- **Hosting (AWS):** Amplify (frontend), Lambda running the backend as one ARM64 Docker image from ECR (the API through Mangum, and an hourly sync worker with its own handler), API Gateway, EventBridge Scheduler, Route 53; CloudWatch alarms with SNS email alerts for failed or stalled syncs.
- **CI/CD:** GitHub Actions: checks on every pull request, an OIDC-authenticated backend deploy, and a scheduled database query twice a week; gitleaks secret scanning in git hooks and CI.
- **Testing and quality:** pytest (on SQLite and Postgres), Vitest with React Testing Library and MSW, Ruff, mypy, ESLint, `tsc`.
- **Local development:** Docker Compose (Postgres, backend, frontend with made-up data).

More detail: [docs/CODEBASE.md](docs/CODEBASE.md) (how the code works) and [docs/hosting/architecture_summary.md](docs/hosting/architecture_summary.md) (production architecture).
