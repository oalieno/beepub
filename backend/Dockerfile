FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libarchive13t64 \
    libmagic1 \
    postgresql-client \
    && rm -rf /var/lib/apt/lists/*

# (A fixed uv: a build next month is the build of today.)
COPY --from=ghcr.io/astral-sh/uv:0.12.19 /uv /uvx /usr/local/bin/

ENV UV_COMPILE_BYTECODE=1
# The image never wants the dev group: without this every `uv run` at
# container start re-syncs it (downloading ruff, pytest...), which is slow
# and fails outright on a host with no internet.
ENV UV_NO_DEV=1

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY . .

# Set by CI to the release version (e.g. 0.2.0); source builds report "dev"
ARG APP_VERSION=dev
ENV APP_VERSION=$APP_VERSION

RUN mkdir -p /data/app /data/books /data/covers /data/illustrations

COPY migrate.sh start.sh /app/
RUN chmod +x /app/migrate.sh /app/start.sh
CMD ["/app/start.sh"]
