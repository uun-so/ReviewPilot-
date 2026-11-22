from __future__ import annotations

from typing import Any, Callable


class FakeProvider:
    """Deterministic provider for tests; no network."""

    def __init__(self, handler: Callable[..., tuple[dict[str, Any], dict[str, int]]]):
        self.handler = handler
        self.calls: list[dict[str, Any]] = []

    def complete_json(self, **kwargs: Any) -> tuple[dict[str, Any], dict[str, int]]:
        self.calls.append(kwargs)
        return self.handler(**kwargs)


class FakeEmbedder:
    """Tiny deterministic embedder: known synonym groups share a dimension."""

    model_id = "fake-embedder"
    dimension = 5

    _groups = (
        ("timeout", "超时", "default", "默认", "global", "全局"),
        ("json", "ensure_ascii", "unicode", "转义"),
        ("path", "mkdir", "目录", "parent", "父目录"),
        ("logging", "handler", "stderr", "日志"),
    )

    def embed(self, texts):
        vectors = []
        for text in texts:
            lower = text.lower()
            vector = [
                1.0 if any(keyword in lower for keyword in group) else 0.0
                for group in self._groups
            ]
            vector.append(0.0 if any(vector) else 1.0)
            vectors.append(vector)
        return vectors
