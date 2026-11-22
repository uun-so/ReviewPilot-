"""Configuration models and loader.

The effective sensitivity is the stricter of the manifest and the config
(see docs/adr/0011-privacy-provider-boundary.md).
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

import yaml
from pydantic import BaseModel, Field

Sensitivity = Literal["public", "internal", "confidential"]
Effort = Literal["none", "low", "high", "max"]
RetrievalMode = Literal["bm25", "hybrid", "agent"]

_SENSITIVITY_RANK: dict[Sensitivity, int] = {
    "public": 0,
    "internal": 1,
    "confidential": 2,
}


class ModelConfig(BaseModel):
    extraction: str = "deepseek-flash"
    query: str = "deepseek-flash"
    judge: str = "deepseek-v4-pro"
    verifier: str = "deepseek-v4-pro"
    judge_effort: Effort = "none"
    verifier_effort: Effort = "low"


class RetrievalConfig(BaseModel):
    """Retrieval is BM25 by default; hybrid/agent require an embedding index."""

    mode: RetrievalMode = "bm25"
    embedding_model: str = (
        "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    )
    top_k: int = Field(default=6, ge=1, le=20)
    candidate_k: int = Field(default=20, ge=1, le=100)
    hybrid_alpha: float = Field(default=0.3, ge=0.0, le=1.0)
    agent_max_rounds: int = Field(default=2, ge=1, le=4)
    agent_max_queries: int = Field(default=3, ge=1, le=5)
    agent_max_chunks: int = Field(default=12, ge=1, le=30)


class ReportConfig(BaseModel):
    annotated: bool = True


class AppConfig(BaseModel):
    kb: Path = Path("kb/demo")
    sensitivity: Sensitivity = "public"
    concurrency: int = Field(default=4, ge=1, le=64)
    models: ModelConfig = Field(default_factory=ModelConfig)
    retrieval: RetrievalConfig = Field(default_factory=RetrievalConfig)
    report: ReportConfig = Field(default_factory=ReportConfig)


def stricter_sensitivity(a: Sensitivity, b: Sensitivity) -> Sensitivity:
    """Return the stricter of two sensitivity levels."""
    return a if _SENSITIVITY_RANK[a] >= _SENSITIVITY_RANK[b] else b


def load_config(path: Optional[Path] = None) -> AppConfig:
    """Load ``reviewpilot.yaml``; missing default file yields defaults.

    An explicitly supplied path must exist. Relative ``kb`` paths are resolved
    against the config file's directory, not the current working directory.
    """
    candidate = path or Path("reviewpilot.yaml")
    if not candidate.exists():
        if path is not None:
            raise FileNotFoundError(f"config file not found: {candidate}")
        return AppConfig()

    raw = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
    config = AppConfig.model_validate(raw)
    if not config.kb.is_absolute():
        config = config.model_copy(update={"kb": (candidate.parent / config.kb).resolve()})
    return config
