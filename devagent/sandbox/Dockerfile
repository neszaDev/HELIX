# devagent verification sandbox (ARCHITECTURE §15). Built by `devagent sandbox build` from the
# base branch's dependency manifests only: no repository code is copied in. Gate runs mount the
# task worktree at /work, with no network, as a non-root user, on a read-only root.
FROM python:3.12-slim
COPY --from=node:22-bookworm-slim /usr/local/bin/node /usr/local/bin/node
COPY --from=node:22-bookworm-slim /usr/local/lib/node_modules /usr/local/lib/node_modules
COPY --from=ghcr.io/astral-sh/uv:0.12.13 /uv /usr/local/bin/uv
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && npm install -g --no-fund --no-audit pnpm@11.9.0 \
 && apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*

# Web dependencies at /work/node_modules: the worktree bind mount hides /work, so gate runs get
# them back through a read-only volume seeded from this layer.
WORKDIR /work
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
# Tools write caches inside node_modules; gate runs mount a tmpfs on each of these.
RUN pnpm install --frozen-lockfile && rm -rf /root/.cache /root/.local/share/pnpm \
 && mkdir -p node_modules/.vite-temp node_modules/.vite node_modules/.cache

# API environment outside /work, with the dev group (pytest, ruff, mypy).
ENV UV_PROJECT_ENVIRONMENT=/opt/api-venv UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1
COPY api/pyproject.toml api/uv.lock api/.python-version /opt/api/
RUN cd /opt/api && uv sync --frozen --no-install-project && rm -rf /root/.cache
ARG EMBEDDING_MODEL=BAAI/bge-small-en-v1.5
RUN /opt/api-venv/bin/python -c "import sys; from fastembed import TextEmbedding; TextEmbedding(sys.argv[1], cache_dir='/opt/models')" "$EMBEDDING_MODEL" \
 && chmod -R a+rX /opt /work/node_modules

ENV UV_NO_SYNC=1 UV_FROZEN=1 UV_OFFLINE=1 UV_PYTHON_DOWNLOADS=never HF_HUB_OFFLINE=1 \
    MODELS_DIR=/opt/models PATH=/opt/api-venv/bin:$PATH
