"""In-process fastembed model, loaded once per process from bundled files; never downloads."""

from functools import cache
from pathlib import Path
from typing import Any

from fastembed import TextEmbedding
from tokenizers import Tokenizer

from app.core.config import get_settings

# bge-small-en-v1.5 model card: short queries get this instruction; passages get none.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


@cache
def _model() -> TextEmbedding:
    settings = get_settings()
    return TextEmbedding(
        settings.embedding_model, cache_dir=str(settings.models_dir), local_files_only=True
    )


@cache
def _tokenizer() -> Tokenizer:
    inner: Any = _model().model  # fastembed keeps the HF tokenizer on its ONNX wrapper
    tokenizer = Tokenizer.from_str(inner.tokenizer.to_str())
    tokenizer.no_truncation()
    tokenizer.no_padding()
    return tokenizer


def token_spans(text: str) -> list[tuple[int, int]]:
    """Character offsets of each model token, without special tokens."""
    return list(_tokenizer().encode(text, add_special_tokens=False).offsets)


def query_tokens(text: str) -> list[str]:
    """The model's tokens for `text`, without special tokens (eval diagnostics)."""
    return list(_tokenizer().encode(text, add_special_tokens=False).tokens)


def model_dir() -> Path:
    """The snapshot directory the model was loaded from (eval fingerprint)."""
    # shortcut: reads fastembed's private _model_dir; if an upgrade drops it this raises.
    path = getattr(_model().model, "_model_dir", None)
    if path is None:
        raise RuntimeError("fastembed does not expose the loaded model directory")
    return Path(path)


def count_tokens(text: str) -> int:
    return len(_tokenizer().encode(text, add_special_tokens=False).ids)


def embed_passages(texts: list[str]) -> list[list[float]]:
    return [v.tolist() for v in _model().passage_embed(texts)]


def embed_query(text: str) -> list[float]:
    vector: list[float] = next(iter(_model().query_embed(QUERY_PREFIX + text))).tolist()
    return vector
