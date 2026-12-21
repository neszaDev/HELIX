"""Download the embedding model into MODELS_DIR (build time only).

Run: `python -m app.cli.fetch_models`.
"""

from fastembed import TextEmbedding

from app.core.config import get_settings

if __name__ == "__main__":
    settings = get_settings()
    TextEmbedding(settings.embedding_model, cache_dir=str(settings.models_dir))
    print(f"{settings.embedding_model} ready in {settings.models_dir}")
