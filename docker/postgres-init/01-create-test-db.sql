-- Runs once, when the Compose `db` volume is first created (docker-entrypoint-initdb.d).
-- `test` is where TEST_DATABASE_URL points; the tests then create and use test_<branch>.
CREATE DATABASE test;
