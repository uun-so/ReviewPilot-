"""Local embedding adapter.

The core CLI only depends on the ``Embedder`` protocol; ``fastembed`` is an
optional ``[retrieval]`` extra and is imported lazily so BM25-only installs
stay lightweight.
"""

from __future__ import annotations

from typing import Protocol, Sequence

DEFAULT_EMBEDDING_MODEL = (
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
)


class EmbeddingError(RuntimeError):
    """Embedding model is unavailable, failed to load, or returned bad output."""


class Embedder(Protocol):
    model_id: str

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one vector per input text."""
        ...


class FastEmbedder:
    """ONNX-based local embeddings via fastembed (no torch required)."""

    def __init__(self, model_name: str = DEFAULT_EMBEDDING_MODEL) -> None:
        try:
            from fastembed import TextEmbedding
        except ImportError as exc:  # pragma: no cover - depends on optional extra
            raise EmbeddingError(
                "未安装本地 embedding 依赖。请运行："
                "pip install 'reviewpilot[retrieval]'"
            ) from exc

        try:
            self._model = TextEmbedding(model_name=model_name)
        except Exception as exc:  # model download/load failures
            raise EmbeddingError(
                f"加载本地 embedding 模型失败（{model_name}）：{exc}"
            ) from exc
        self.model_id = model_name

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            vectors = self._model.embed(list(texts))
            return [[float(value) for value in vector] for vector in vectors]
        except Exception as exc:
            raise EmbeddingError(f"本地 embedding 计算失败：{exc}") from exc
