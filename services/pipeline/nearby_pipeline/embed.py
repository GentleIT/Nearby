"""Векторные представления событий (мультиязычная модель, локально через ONNX).

paraphrase-multilingual-MiniLM-L12-v2 понимает русский и казахский тексты,
даёт векторы размерности 384 (столбец events.embedding vector(384)) и
работает на CPU без внешних API.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np

MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
DIM = 384


@lru_cache(maxsize=1)
def _model():
    from fastembed import TextEmbedding

    return TextEmbedding(model_name=MODEL_NAME)


def embed(texts: list[str]) -> list[np.ndarray]:
    vecs = list(_model().embed(texts))
    return [v / (np.linalg.norm(v) or 1.0) for v in vecs]


def embed_one(text: str) -> np.ndarray:
    return embed([text])[0]


def event_text(title: str | None, description: str | None, place: str | None) -> str:
    return ". ".join(x for x in (title, description, place) if x)


def as_array(v) -> np.ndarray:
    """pgvector отдаёт объект Vector, а не массив numpy."""
    if hasattr(v, "to_numpy"):
        v = v.to_numpy()
    return np.asarray(v, dtype=np.float32)


def cosine(a, b) -> float:
    a, b = as_array(a), as_array(b)
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    if na == 0 or nb == 0:
        return 0.0
    return float(np.dot(a, b) / (na * nb))
