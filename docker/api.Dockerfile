# Build context: ./api
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY --from=ghcr.io/astral-sh/uv:0.12.13 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project
# Bundle the embedding model at build time; the app never downloads at runtime (ADR-0007).
ARG EMBEDDING_MODEL=BAAI/bge-small-en-v1.5
RUN .venv/bin/python -c "import sys; from fastembed import TextEmbedding; TextEmbedding(sys.argv[1], cache_dir='/app/models')" "$EMBEDDING_MODEL"
ENV HF_HUB_OFFLINE=1
COPY app ./app
COPY alembic.ini ./
COPY migrations ./migrations
COPY evals ./evals
COPY --chmod=755 docker-entrypoint.sh ./
# The eval CLI writes (or rewrites a shipped) results file here when run in the container.
RUN useradd --system --uid 10001 helix && chown -R helix /app/evals/results
USER helix
ENV PATH=/app/.venv/bin:$PATH
EXPOSE 8000
ENTRYPOINT ["./docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--no-access-log"]
