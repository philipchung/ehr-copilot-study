# Study app for clinical assessment and planning

This publication version collects utility ratings and grades in one questionnaire.
The study used a separate grading step. This version starts from one fresh
database schema and cannot upgrade a database from the study.

## Start an isolated demo

Use Python 3.11, uv, Docker Compose, Node 22 and npm. Start in this directory.
Use an empty local PostgreSQL volume. Keep the demo on localhost.
The built-in accounts and database password are public examples.

**Warning** — The seed command resets the selected database. Check your environment
and local configuration first. Never point this command at a database with existing work.

1. Run `docker compose up -d --wait` and wait for PostgreSQL to accept connections.
2. Run `uv run --locked study-app refresh-dev --seed`.
3. Run `uv run --locked study-app run-api --api-only`.
4. In another terminal, run `npm --prefix frontend ci`.
5. Run `npm --prefix frontend run dev`.
6. Open http://127.0.0.1:5174 and sign in as `rater-b` with `rater-b-pass`.
7. Use `admin` with `admin-pass` to inspect tasks and exports.

## Grade a questionnaire

The case clinician and both reviewers use the same rules. Enter harm severity
(0–4) and operational consequence (0–2) for each Helpful or Harmful section,
a Yes answer to Near Miss, and a Changed, Refined or Confirmed Plan.
Helpful, Near Miss and Plan Impact grades describe potential consequences averted.
Harmful grades describe potential consequences caused. Zero is a recorded grade.
An inapplicable grade is null. Drafts can omit required grades. Submissions cannot.

The CSV and Parquet exports include two grades per section and four case-level
grade columns. The efficiency questionnaire has no grades.

## Verify

See the [development guide](DEVELOPMENT.md) for additional setup.
From the repository root, run `make check-study-app-python` and
`npm --prefix packages/study_app/frontend run test:e2e:install`.
Then run `npm --prefix packages/study_app/frontend run test:e2e:release`.
The browser tests reset the dedicated local `study_app_e2e` database.
Use only disposable databases for tests.
