# The whole website in one container: Showdown (localhost:8000, private) and Django ($PORT).
# Needs checkpoints/rl/{model.pt,config.json,vocab.json} and data/teams/test.jsonl.

FROM node:24-bookworm-slim AS frontend
WORKDIR /app
COPY web/frontend/package.json web/frontend/package-lock.json web/frontend/.npmrc ./
RUN npm ci
COPY web/frontend/ ./
RUN npm run build

FROM node:24-bookworm AS showdown
# Pinned, so a rebuild can't change the rules or the legal teams under the bot.
ARG SHOWDOWN_COMMIT=74a9e01ef58fcef28058118cd5a6c46ee94af934
WORKDIR /showdown
RUN git init -q \
 && git fetch -q --depth 1 https://github.com/smogon/pokemon-showdown.git "$SHOWDOWN_COMMIT" \
 && git checkout -q FETCH_HEAD \
 && npm install \
 && cp config/config-example.js config/config.js \
 && node build \
 && rm -rf .git

FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 && rm -rf /var/lib/apt/lists/*
# Django also runs node, to check teams and to read the team builder's data.
COPY --from=showdown /usr/local/bin/node /usr/local/bin/node
COPY --from=showdown /showdown /showdown
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --extra cpu --extra web
COPY pokeml pokeml
COPY scripts scripts
COPY web/api web/api
COPY data/teams/test.jsonl data/teams/test.jsonl
COPY checkpoints/rl/model.pt checkpoints/rl/config.json checkpoints/rl/vocab.json checkpoints/rl/
COPY --from=frontend /app/build web/frontend/build
COPY start.sh ./
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 SHOWDOWN_DIR=/showdown DJANGO_DEBUG=0 PORT=8080
CMD ["bash", "start.sh"]
