from __future__ import annotations

import json
from pathlib import Path

import pytest

from reviewpilot.claims.anchor import AnchoredClaim
from reviewpilot.config import AppConfig, RetrievalConfig
from reviewpilot.index.fts import (
    EmbeddingIndexError,
    build_index,
    inspect_index,
    search_index,
)
from reviewpilot.retrieve.embedder import EmbeddingError
from reviewpilot.retrieve.service import verify_claim

from tests.fakes import FakeEmbedder, FakeProvider


def test_vector_index_and_hybrid_search(kb_dir: Path) -> None:
    embedder = FakeEmbedder()
    stats = build_index(kb_dir, embedder=embedder)
    assert stats.vectors == stats.chunks > 0
    assert stats.embedding_model == "fake-embedder"

    inspection = inspect_index(kb_dir)
    assert inspection.vectors == stats.vectors
    assert inspection.meta["embedding_model"] == "fake-embedder"

    rows = search_index(
        kb_dir,
        "默认超时",
        mode="hybrid",
        embedder=embedder,
        limit=3,
    )
    assert rows
    assert rows[0]["doc_id"] == "sources/http.md"
    assert rows[0]["match_mode"] == "hybrid"

    bm25_rows = search_index(kb_dir, "默认值", limit=3)
    assert bm25_rows
    assert bm25_rows[0]["doc_id"] == "sources/http.md"


def test_hybrid_requires_vectors_and_embedder(kb_dir: Path) -> None:
    build_index(kb_dir)
    with pytest.raises(EmbeddingIndexError, match="--embed"):
        search_index(
            kb_dir,
            "timeout",
            mode="hybrid",
            embedder=FakeEmbedder(),
        )

    build_index(kb_dir, embedder=FakeEmbedder())
    with pytest.raises(EmbeddingError):
        search_index(kb_dir, "timeout", mode="hybrid")


def test_hybrid_rejects_different_embedding_model(kb_dir: Path) -> None:
    class OtherEmbedder(FakeEmbedder):
        model_id = "other-embedder"

    build_index(kb_dir, embedder=FakeEmbedder())
    with pytest.raises(EmbeddingIndexError, match="模型"):
        search_index(
            kb_dir,
            "timeout",
            mode="hybrid",
            embedder=OtherEmbedder(),
        )


def test_agent_retrieves_again_after_uncertain(kb_dir: Path) -> None:
    embedder = FakeEmbedder()
    build_index(kb_dir, embedder=embedder)
    config = AppConfig(
        kb=kb_dir,
        concurrency=1,
        retrieval=RetrievalConfig(
            mode="agent",
            top_k=3,
            candidate_k=5,
            agent_max_rounds=2,
            agent_max_queries=2,
            agent_max_chunks=6,
        ),
    )
    claim = AnchoredClaim(
        sentence_id="s1",
        quote="HTTPConnection 默认超时为 30 秒。",
        char_start=0,
        char_end=30,
    )
    judge_calls = {"count": 0}

    def handler(**kwargs):
        if kwargs["schema_name"] == "retrieval_queries":
            return {"queries": ["默认超时"]}, {"input_tokens": 2, "output_tokens": 1}
        if kwargs["schema_name"] in {"claim_judgment", "claim_judgment_retry"}:
            judge_calls["count"] += 1
            if judge_calls["count"] == 1:
                return (
                    {
                        "verdict": "uncertain",
                        "basis_doc_id": "",
                        "reason": "需要更多证据",
                        "evidence": [],
                    },
                    {"input_tokens": 3, "output_tokens": 1},
                )
            payload = json.loads(kwargs["input"])
            chunk = payload["chunks"][0]
            return (
                {
                    "verdict": "supported",
                    "basis_doc_id": chunk["doc_id"],
                    "reason": "文档写明默认值",
                    "evidence": [
                        {
                            "chunk_id": chunk["chunk_id"],
                            "quote": "默认值为 30 秒。",
                            "relation": "supports",
                        }
                    ],
                },
                {"input_tokens": 4, "output_tokens": 2},
            )
        if kwargs["schema_name"] == "claim_verification":
            return (
                {"verdict": "supported", "reason": "引用直接支持"},
                {"input_tokens": 1, "output_tokens": 1},
            )
        raise AssertionError(kwargs["schema_name"])

    provider = FakeProvider(handler)
    verification = verify_claim(provider, claim, kb_dir, config, embedder)

    assert verification.outcome.verdict == "supported"
    assert len(verification.events) == 2
    assert verification.events[0]["verdict"] == "uncertain"
    assert verification.events[1]["verdict"] == "supported"
    assert verification.events[1]["queries"] == ["默认超时"]
    assert provider.calls[0]["schema_name"] == "retrieval_queries"
    assert judge_calls["count"] == 2
