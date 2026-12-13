
### Database Setup on Supabase
1. Sign up at supabase.com and create Soccer Matches project
2. Chose "Only Connection String" when asked what type of connections you plan to use, as it is more efficient to connect in Python using the connection string than Supabase's "Data API"
3. Add `SUPABASE_URL`, `SUPABASE_KEY`, and `DATABASE_URL` variables to .env. These can be found in Supabase as the project URL, public API key, and database connection string, respectively.
4. Create models.py file
5. Set up Alembic ([Alembic Setup](#Alembic%20Setup))
### Alembic Setup
1. In Terminal, from project root, run `alembic init alembic`. A folder named `alembic` and a file named `alembic.ini` should be created at the project root.
2. In `alembic.ini`, find the line that starts with `sqlalchemy.url` and replace it with the following so that alembic gets the` DATABASE_URL` property from the .env file: `sqlalchemy.url = %(DATABASE_URL)s`
3. Update `alembic/env.py` file to tell Alembic where to find the Table Blueprints (Models)
	1. Add the very top (right under `from logging.config import fileConfig` add the below lines so that Alembic can see the backend folder):
		```python
			import sys 
			from os.path import abspath, dirname 
			sys.path.insert(0, abspath(dirname(dirname(__file__))))
			sys.path.insert(0, abspath(dirname(dirname(__file__)) + "/backend"))
		```
	2. Add the below import statements
	```python
			from app.database import Base 
			from app.models import Team, Match, Competition
	```
	3. Set the `target_metadata` variable to equal `Base.metadata`
4. Run this command in project root to tell Alembic to make the Supabase database match the Models defined in the code: `alembic revision --autogenerate -m "create initial tables"`. Should see a new file under `alembic/versions` with create table scripts.
	- I had to make more changes to `alembic/env.py` to get it working, see that file for reference. I also had change Supabase to use Transaction Poller instead of Direct Connection.
5. Tell Supabase to actually create the tables by running `alembic upgrade head`. (Initial setup, when `.env` pointed at Supabase. Today `backend/.env` points at the local database: see [Applying a migration to production](#applying-a-migration-to-production).) This runs the latest file in the `alembic/versions` folder and runs that scrip to create the tables. Can see the tables created in Alembic under the "Table Editor" section.

### Creating Local Test Database
1. Check if PostgreSQL is installed on computer using `psql --version` (I ran all these commands from root of project)
2. If not, install it
	1. `brew install postgresql@14`
	2. `brew services start postgresql@14`
3. `brew services list` should show 'started' in green
4. Create local db using `createdb matches_db`
5. In .env file, add this line: `DATABASE_URL=postgresql://localhost/football_db`
6. Follow instructions below for [Updating DB Using Alembic](#Updating%20DB%20Using%20Alembic)
7. Install TablePlus to view test database on Mac
	1. Go to [tableplus.com](https://tableplus.com/) and download and install the Mac version.
	2. Navigate to Create Connection, select PostgreSQL, enter the following details:
		1. Name: `Matches DB` (or whatever you want)
		2. Host: `127.0.0.1` (or `localhost`)
		3. Port: `5432`
		4. User: Your Mac username (leave blank if unsure)
		5. Password: (Leave blank if you didn't set one during `brew` install)
		6. Database: `matches_db`
		7. Click Connect, and you should see the tables / data
### Updating DB Using Alembic
1. Update `models.py`
2. From root of project, run `alembic revision --autogenerate -m "your_message"`
3. Run `alembic upgrade head`

### Testing a migration locally before production
Run it on a throwaway database first, never on Supabase. With the test Postgres from [local_testing.md](local_testing.md#against-postgres) running:
```
docker exec test-postgres psql -U postgres -c "CREATE DATABASE migration_check"
PYTHON_DOTENV_DISABLED=1 DATABASE_URL=postgresql://postgres:postgres@localhost:5433/migration_check venv/bin/alembic upgrade head
PYTHON_DOTENV_DISABLED=1 DATABASE_URL=postgresql://postgres:postgres@localhost:5433/migration_check venv/bin/alembic check
PYTHON_DOTENV_DISABLED=1 DATABASE_URL=postgresql://postgres:postgres@localhost:5433/migration_check venv/bin/alembic downgrade -1
docker exec test-postgres psql -U postgres -c "DROP DATABASE migration_check"
```
(from the repo root). `PYTHON_DOTENV_DISABLED=1` keeps Alembic from reading `backend/.env`, so it can only reach the URL on the line. `alembic check` should print `No new upgrade operations detected.`: the migrations build exactly what `models.py` describes. `backend/tests/test_migrations.py` does all of this on every test run (SQLite, and Postgres with `TEST_DATABASE_URL`); add a case there for a migration that changes data.

### Applying a migration to production
Owner only (CLAUDE.md rule 1). **A plain `alembic upgrade head` from the repo root does not reach production**: Alembic reads `DATABASE_URL` from `backend/.env`, which points at your local database. Pass the production URL on the command line instead, from the clipboard, so it never appears in the command, your shell history or an agent session. This happened with #12: the migration went to the local database, the deploy went out, and every sign-in on the live site returned `500` (`relation "login_attempts" does not exist`) until the API Lambda's database was migrated too.

1. Copy the API Lambda's `DATABASE_URL`: AWS console → Lambda → `soccer-match-tracker-api` → Configuration → Environment variables. That is the database the live API uses.
2. Check the clipboard holds the production (Supabase) URL, without showing it. This should print `1`; `0` means stop and copy it again from the Lambda console (a URL from `backend/.env` points at your local database and prints `0`):
   ```
   pbpaste | grep -ci '^postgres.*supabase'
   ```
3. From the repo root (the main folder, on an up-to-date `main`), see where production is. It should print the `down_revision` of the PR's first new migration; if it prints anything else, stop:
   ```
   PYTHON_DOTENV_DISABLED=1 DATABASE_URL="$(pbpaste)" venv/bin/alembic current
   ```
4. Apply it, then run step 3 again: it should print the new revision with `(head)`.
   ```
   PYTHON_DOTENV_DISABLED=1 DATABASE_URL="$(pbpaste)" venv/bin/alembic upgrade head
   ```

Type these commands rather than copying them: copying a command replaces the URL in the clipboard, and Alembic then fails with `Could not parse SQLAlchemy URL` (before connecting, so nothing changes). `PYTHON_DOTENV_DISABLED=1` makes Alembic ignore `backend/.env` entirely, so it can only reach the URL on the line; an empty clipboard makes it refuse to start instead of falling back to another database. None of these commands print the password (a connection error shows the host and port).

Order: usually **before** the backend deploy ([github_actions_deploy.md](../hosting/github_actions_deploy.md)), so the new code finds its tables and columns; the PR's Release section says which. After the deploy, check a route that uses the changed tables on the live API, not only `/health`, which never touches the database (for #12: a sign-in with a made-up email and a wrong password returns `401`, not `500`).

## Resetting Alembic History and Rebuilding Database
### Step 1: Clear out the old version files

Delete everything inside your local `alembic/versions/` directory so Alembic completely forgets your broken migration history:

Bash

```
rm alembic/versions/*.py
```

### Step 2: Clear out the Supabase Database

Run the schema reset script in your **Supabase SQL Editor** to ensure there are zero tables, ghost indexes, or old tracking data left:

SQL

```
DROP SCHEMA public CASCADE;
CREATE SCHEMA public;
GRANT ALL ON SCHEMA public TO postgres;
GRANT ALL ON SCHEMA public TO anon;
GRANT ALL ON SCHEMA public TO authenticated;
```

### Step 3: Generate the New Baseline Migration

Because your Supabase database is now completely empty, running the autogenerate command while pointing to it will force Alembic to look at your current Python models and write a single, clean file to build everything from scratch.

Run this in your Mac terminal **against the Supabase database**, from the repo root. First copy the production URL and check it (steps 1–2 of [Applying a migration to production](#applying-a-migration-to-production)); type the commands below rather than copying them, so the clipboard keeps the URL. Don't edit `backend/.env`: it stays pointed at your local database.

```
PYTHON_DOTENV_DISABLED=1 DATABASE_URL="$(pbpaste)" venv/bin/alembic revision --autogenerate -m "initial_schema_baseline"
```

Open this newly generated file inside `alembic/versions/`. You will see it contains a single `upgrade()` function that sequentially builds all your tables (`competitions`, `teams`, `matches`, `users`, `user_matches`) and sets up their constraints correctly in one shot.

### Step 4: Run the Migration

Apply the clean baseline schema to Supabase, the same way (a plain `alembic upgrade head` would update your local database instead):

```
PYTHON_DOTENV_DISABLED=1 DATABASE_URL="$(pbpaste)" venv/bin/alembic upgrade head
```

### Step 5: Reset your local database

Your local database still has the old tables and an `alembic_version` row for a revision Step 1 deleted, so the next upgrade would fail with `Can't locate revision`. Empty it like Step 2, but locally: run this against the database `backend/.env` points at (e.g. in TablePlus, or `psql` with that database), never in the Supabase SQL Editor this time. It's Step 2 without the `anon` and `authenticated` grants: those roles exist only on Supabase.
```
DROP SCHEMA public CASCADE;
CREATE SCHEMA public;
GRANT ALL ON SCHEMA public TO postgres;
```

### Step 6: Sync your local database

`backend/.env` points at your local database, so the plain upgrade command builds it from the new baseline:

```
venv/bin/alembic upgrade head
```
