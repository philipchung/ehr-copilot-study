FROM node:22-alpine AS frontend-build

ARG STUDY_APP_CODE_REVISION=unknown
ENV VITE_STUDY_APP_CODE_REVISION=${STUDY_APP_CODE_REVISION}

WORKDIR /app/packages/study_app/frontend
COPY packages/study_app/frontend/package.json packages/study_app/frontend/package-lock.json ./
RUN npm ci
COPY packages/study_app/frontend ./
RUN npm run build

FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV VIRTUAL_ENV=/app/.venv
ENV PATH="/app/.venv/bin:${PATH}"
ENV EHR_COPILOT_STUDY_ROOT=/app

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates gnupg wget \
    && wget -qO- https://www.postgresql.org/media/keys/ACCC4CF8.asc \
        | gpg --dearmor -o /usr/share/keyrings/postgresql.gpg \
    && . /etc/os-release \
    && echo "deb [signed-by=/usr/share/keyrings/postgresql.gpg] https://apt.postgresql.org/pub/repos/apt ${VERSION_CODENAME}-pgdg main" \
        > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-17 \
    && rm -rf /var/lib/apt/lists/*

RUN mkdir -p /var/lib/study_app

RUN pip install --no-cache-dir uv==0.6.3

COPY pyproject.toml ./pyproject.toml
COPY uv.lock ./uv.lock
COPY packages/analysis/pyproject.toml packages/analysis/pyproject.toml
COPY packages/simulation/pyproject.toml packages/simulation/pyproject.toml
COPY packages/utils/pyproject.toml packages/utils/pyproject.toml
COPY packages/study_app/pyproject.toml packages/study_app/pyproject.toml
COPY packages/utils/src packages/utils/src
COPY packages/study_app/src packages/study_app/src
COPY packages/study_app/alembic packages/study_app/alembic
COPY packages/study_app/alembic.ini packages/study_app/alembic.ini
COPY --from=frontend-build /app/packages/study_app/frontend/dist packages/study_app/frontend/dist

RUN python -m venv "${VIRTUAL_ENV}" \
    && uv sync --locked --no-dev --package study-app \
    && chmod -R a+rX /app/packages "${VIRTUAL_ENV}"

EXPOSE 8740

CMD ["study-app", "run-api", "--host", "0.0.0.0", "--port", "8740"]
