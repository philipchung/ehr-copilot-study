#!/usr/bin/env bash

set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${script_dir}"

compose=(docker compose)
db_user="${STUDY_APP_DB_USER:-study_app}"
db_name="${STUDY_APP_DB_NAME:-study_app}"

echo "Ensuring local PostgreSQL is running..."
"${compose[@]}" up -d study_app_postgres

echo "Waiting for PostgreSQL to accept connections..."
for attempt in $(seq 1 60); do
  if "${compose[@]}" exec -T study_app_postgres pg_isready -U "${db_user}" -d "${db_name}" >/dev/null 2>&1; then
    break
  fi

  if [[ "${attempt}" == "60" ]]; then
    echo "PostgreSQL did not become ready in time." >&2
    exit 1
  fi

  sleep 1
done

# Avoid uv's active-venv mismatch warning when another repo's virtualenv is active.
unset VIRTUAL_ENV || true

exec uv run study-app refresh-dev --run-api "$@"
