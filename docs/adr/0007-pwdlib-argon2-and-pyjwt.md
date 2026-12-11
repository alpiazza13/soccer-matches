# ADR-0007: Password hashing with pwdlib (Argon2) and JWTs with PyJWT

- Status: accepted
- Date: 2026-12-11

## Context
Authentication (`backend/app/utils/security.py`) used Passlib's bcrypt scheme and `python-jose` (#11):

- Passlib is unmaintained. It logs a (harmless) error with bcrypt 4.1+ and fails with bcrypt 5, whose refusal of passwords over 72 bytes breaks Passlib's startup self-test, which is why `bcrypt` was pinned to 4.0.1.
- `python-jose` pulled in `ecdsa`, `rsa`, `pyasn1` and `cryptography`, none of which an HS256 app needs.
- FastAPI's documentation now uses `pwdlib` and `PyJWT` instead.

Every stored password is a bcrypt hash, and the app can't rehash one without the plain password, which it only sees at login.

The API runs in an AWS Lambda whose memory size isn't recorded in the repo. AWS's default is 128 MB. Argon2's cost is mostly memory, used on every sign-up and login.

## Decision
- **pwdlib** with `PasswordHash((Argon2Hasher(memory_cost=19456, time_cost=2, parallelism=1), BcryptHasher()))`.
  - New hashes are Argon2id, with OWASP's minimum recommended settings (19 MiB, 2 passes, 1 lane) instead of pwdlib's defaults (64 MiB, 3 passes, 4 lanes). That fits a small Lambda, which has well under one CPU, so extra lanes wouldn't help.
  - Existing bcrypt hashes still verify.
  - A successful login replaces a bcrypt hash, or an Argon2 hash with other settings, through `verify_and_update`.
- **PyJWT**, HS256, with `exp` and `sub` required.
- The token subject is the user's id, not the email.
- Tokens last 24 hours by default (`ACCESS_TOKEN_EXPIRE_MINUTES=1440`).
- Sign-up requires 12-character passwords.
- `passlib`, `python-jose`, `ecdsa`, `rsa`, `pyasn1` and `cryptography` leave `requirements.txt`. `bcrypt` moves to 5.x.

## Alternatives considered
- **Keep Passlib, pinned:** this leaves `bcrypt` stuck on an old version forever, on a library that gets no fixes.
- **pwdlib with bcrypt only:** smaller change, but bcrypt silently ignores everything past 72 bytes (bcrypt 5 now refuses such passwords), and Argon2 is OWASP's first choice.
- **pwdlib's default Argon2 settings:** 64 MiB a hash risks running out of memory in a 128 MB Lambda.
- **Rehash every password at once:** impossible without the plain passwords. Forcing resets would mean email, which the app doesn't have.
- **Keep the email as the subject:** a changed email would orphan tokens, and the id is the stable key.

## Consequences
- Hashes move to Argon2 as people sign in. Accounts that never sign in keep bcrypt hashes, so `BcryptHasher` must stay until no `$2b$` hash is left (`SELECT count(*) FROM users WHERE hashed_password LIKE '$2%'`).
- **Hard to reverse:** after the upgrade, going back to a bcrypt-only library would lock out everyone who has signed in since. A rollback of the backend image to before #11 has the same effect for those users.
- Tokens issued before this change are invalid (email subject), so everyone signs in once after the deploy.
- Passlib and bcrypt < 5 silently cut passwords to 72 bytes; bcrypt 5 raises instead. So a password over 72 bytes against a bcrypt hash is checked on its first 72 bytes, as it was stored, and rehashed whole with Argon2. Otherwise those accounts would be locked out, and there is no reset flow. A stored hash pwdlib can't read is a wrong password (`401`, logged); failing to make a new hash is a `500`, so an Argon2 memory problem shows up as an error, not as "wrong password".
- If the Lambda turns out to have plenty of memory, the Argon2 settings can be raised in `security.py`. Hashes with the old settings are then upgraded at their next login, with no migration.
- PyJWT warns when `SECRET_KEY` is shorter than 32 bytes. Production's key should be at least that long.
