"""SQLite FTS5 + optional local-vector index and search.

BM25 remains the default. ``hybrid`` mode fuses BM25 and cosine-similarity
rankings with weighted Reciprocal Rank Fusion (RRF); embeddings are stored as
float32 BLOBs in the same SQLite index so retrieval stays local and
reproducible. The embedding model is an explicit opt-in dependency.
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import re
import sqlite3
import struct
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import jieba

from reviewpilot.index.chunker import Chunk, chunk_document, estimate_tokens
from reviewpilot.ingest.loader import load_document
from reviewpilot.ingest.manifest import load_manifest
from reviewpilot.retrieve.embedder import Embedder, EmbeddingError

jieba.setLogLevel(logging.ERROR)

_CJK_RUN = re.compile(r"[一-鿿]+")
_ASCII_TOKEN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:/#\-]*")
_RRF_K = 60
_EMBED_BATCH = 64

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE documents (
    doc_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    source_path TEXT NOT NULL,
    source_version TEXT,
    format TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    char_count INTEGER NOT NULL,
    text TEXT NOT NULL
);
CREATE TABLE chunks (
    chunk_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL REFERENCES documents(doc_id),
    ord INTEGER NOT NULL,
    heading_path TEXT NOT NULL,
    text TEXT NOT NULL,
    char_start INTEGER NOT NULL,
    char_end INTEGER NOT NULL,
    token_count INTEGER NOT NULL
);
CREATE VIRTUAL TABLE chunks_fts USING fts5(
    chunk_id UNINDEXED,
    tokens,
    tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TABLE chunk_vectors (
    chunk_id TEXT PRIMARY KEY REFERENCES chunks(chunk_id),
    dim INTEGER NOT NULL,
    vector BLOB NOT NULL
);
"""


class EmbeddingIndexError(RuntimeError):
    """The index has no vectors; rebuild it with ``kb index --embed``."""


@dataclass(frozen=True)
class IndexStats:
    index_path: Path
    documents: int
    chunks: int
    manifest_name: str
    manifest_version: str
    manifest_sha256: str
    sensitivity: str
    vectors: int = 0
    embedding_model: str = ""
    embedding_dim: int = 0


@dataclass(frozen=True)
class IndexInspection:
    index_path: Path
    meta: dict[str, str]
    documents: int
    chunks: int
    vectors: int = 0


_EN_STOPWORDS = {
    "the",
    "a",
    "an",
    "is",
    "are",
    "was",
    "were",
    "of",
    "to",
    "in",
    "on",
    "and",
    "or",
    "for",
    "with",
    "as",
    "by",
    "this",
    "that",
    "it",
    "be",
    "at",
    "from",
}


def tokenize(text: str) -> list[str]:
    """Tokenize mixed Chinese/English text for indexing and querying."""
    tokens: list[str] = []
    for run in _CJK_RUN.findall(text):
        tokens.extend(token for token in jieba.cut_for_search(run) if token.strip())
    tokens.extend(token.lower() for token in _ASCII_TOKEN.findall(text))
    return tokens


def query_tokens(text: str) -> list[str]:
    """Query-side filtering: drop Chinese single characters and EN stopwords.

    If filtering removes everything, fall back to the raw tokens so a query
    made only of stopwords still returns something the judge can reject.
    """
    raw = list(dict.fromkeys(tokenize(text)))
    filtered = [
        token
        for token in raw
        if (token.isascii() and token not in _EN_STOPWORDS)
        or (not token.isascii() and len(token) > 1)
    ]
    return filtered or raw


def _quoted(token: str) -> str:
    return '"' + token.replace('"', '""') + '"'


def _and_expression(tokens: list[str]) -> str:
    return " AND ".join(_quoted(token) for token in tokens)


def _or_expression(tokens: list[str]) -> str:
    return " OR ".join(_quoted(token) for token in tokens)


def _match_expression(query: str) -> str:
    """Legacy helper retained for debugging; search tries AND then OR."""
    tokens = query_tokens(query)
    if not tokens:
        return ""
    return _or_expression(tokens)


def _normalize(vector: Iterable[float]) -> list[float]:
    values = [float(value) for value in vector]
    norm = math.sqrt(sum(value * value for value in values))
    if norm == 0:
        return values
    return [value / norm for value in values]


def _pack_vector(vector: list[float]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def _unpack_vector(blob: bytes, dim: int) -> list[float]:
    return list(struct.unpack(f"<{dim}f", blob))


def _embed_texts(embedder: Embedder, texts: list[str]) -> list[list[float]]:
    vectors: list[list[float]] = []
    for offset in range(0, len(texts), _EMBED_BATCH):
        batch = texts[offset : offset + _EMBED_BATCH]
        embedded = embedder.embed(batch)
        if len(embedded) != len(batch):
            raise EmbeddingError(
                f"embedding 数量不匹配：期望 {len(batch)}，实际 {len(embedded)}"
            )
        vectors.extend(_normalize(vector) for vector in embedded)
    return vectors


def build_index(
    kb_dir: Path, *, embedder: Embedder | None = None
) -> IndexStats:
    kb_dir = kb_dir.resolve()
    loaded = load_manifest(kb_dir)
    documents = [load_document(source) for source in loaded.sources]

    chunks: list[Chunk] = []
    for document in documents:
        chunks.extend(chunk_document(document))

    vectors: list[list[float]] = []
    embedding_model = ""
    embedding_dim = 0
    if embedder is not None and chunks:
        vectors = _embed_texts(embedder, [chunk.text for chunk in chunks])
        embedding_model = embedder.model_id
        embedding_dim = len(vectors[0]) if vectors else 0

    index_path = kb_dir / "index.sqlite"
    temp_path = kb_dir / "index.sqlite.tmp"
    if temp_path.exists():
        temp_path.unlink()

    connection = sqlite3.connect(temp_path)
    try:
        connection.executescript(SCHEMA)
        for document in documents:
            connection.execute(
                """
                INSERT INTO documents
                    (doc_id, title, source_path, source_version, format, sha256, char_count, text)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    document.doc_id,
                    document.title,
                    document.source_path,
                    document.source_version,
                    document.format,
                    document.sha256,
                    len(document.text),
                    document.text,
                ),
            )
        for chunk in chunks:
            connection.execute(
                """
                INSERT INTO chunks
                    (chunk_id, doc_id, ord, heading_path, text, char_start, char_end, token_count)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chunk.chunk_id,
                    chunk.doc_id,
                    chunk.ord,
                    chunk.heading_path,
                    chunk.text,
                    chunk.char_start,
                    chunk.char_end,
                    chunk.token_count,
                ),
            )
            connection.execute(
                "INSERT INTO chunks_fts (chunk_id, tokens) VALUES (?, ?)",
                (chunk.chunk_id, " ".join(tokenize(chunk.text))),
            )

        for chunk, vector in zip(chunks, vectors):
            connection.execute(
                "INSERT INTO chunk_vectors (chunk_id, dim, vector) VALUES (?, ?, ?)",
                (chunk.chunk_id, len(vector), _pack_vector(vector)),
            )

        meta = {
            "schema_version": "2",
            "manifest_name": loaded.manifest.name,
            "manifest_version": loaded.manifest.version,
            "manifest_effective_date": loaded.manifest.effective_date.isoformat(),
            "manifest_sha256": loaded.manifest_sha256,
            "sensitivity": loaded.manifest.sensitivity,
            "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source_count": str(len(documents)),
            "chunk_count": str(len(chunks)),
            "tokenizer": "jieba+unicode61",
            "embedding_model": embedding_model,
            "embedding_dim": str(embedding_dim),
            "vector_count": str(len(vectors)),
            "retrieval": "bm25+vector-rrf",
        }
        connection.executemany(
            "INSERT INTO meta (key, value) VALUES (?, ?)", meta.items()
        )
        connection.commit()
    except Exception:
        connection.close()
        if temp_path.exists():
            temp_path.unlink()
        raise
    else:
        connection.close()

    os.replace(temp_path, index_path)
    return IndexStats(
        index_path=index_path,
        documents=len(documents),
        chunks=len(chunks),
        manifest_name=loaded.manifest.name,
        manifest_version=loaded.manifest.version,
        manifest_sha256=loaded.manifest_sha256,
        sensitivity=loaded.manifest.sensitivity,
        vectors=len(vectors),
        embedding_model=embedding_model,
        embedding_dim=embedding_dim,
    )


def inspect_index(kb_dir: Path) -> IndexInspection:
    index_path = (kb_dir / "index.sqlite").resolve()
    if not index_path.exists():
        raise FileNotFoundError(f"索引不存在：{index_path}（先运行 kb index）")
    connection = sqlite3.connect(index_path)
    try:
        meta = dict(connection.execute("SELECT key, value FROM meta").fetchall())
        documents = connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        chunks = connection.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        try:
            vectors = connection.execute(
                "SELECT COUNT(*) FROM chunk_vectors"
            ).fetchone()[0]
        except sqlite3.OperationalError:
            vectors = 0
    finally:
        connection.close()
    return IndexInspection(
        index_path=index_path,
        meta=meta,
        documents=documents,
        chunks=chunks,
        vectors=vectors,
    )


def _bm25_rows(
    connection: sqlite3.Connection, query: str, limit: int
) -> list[dict]:
    tokens = query_tokens(query)
    if not tokens:
        return []

    def run(expression: str, mode: str) -> list[dict]:
        rows = connection.execute(
            """
            SELECT
                c.chunk_id, c.doc_id, c.ord, c.heading_path, c.text,
                c.char_start, c.char_end, c.token_count,
                d.title, d.source_path, d.source_version, d.format,
                d.text AS document_text,
                bm25(chunks_fts) AS score
            FROM chunks_fts
            JOIN chunks c ON c.chunk_id = chunks_fts.chunk_id
            JOIN documents d ON d.doc_id = c.doc_id
            WHERE chunks_fts MATCH ?
            ORDER BY score
            LIMIT ?
            """,
            (expression, limit),
        ).fetchall()
        results = [dict(row) for row in rows]
        for result in results:
            result["match_mode"] = mode
        return results

    if len(tokens) > 1:
        results = run(_and_expression(tokens), "and")
        if results:
            return results
    return run(_or_expression(tokens), "or")


def _load_vectors(connection: sqlite3.Connection) -> list[tuple[str, list[float]]]:
    try:
        rows = connection.execute(
            "SELECT chunk_id, dim, vector FROM chunk_vectors"
        ).fetchall()
    except sqlite3.OperationalError as exc:
        raise EmbeddingIndexError(
            "索引没有向量表；请运行 reviewpilot kb index --embed"
        ) from exc
    if not rows:
        raise EmbeddingIndexError(
            "索引没有向量；请运行 reviewpilot kb index --embed"
        )
    return [(row[0], _unpack_vector(row[2], row[1])) for row in rows]


def _chunk_details(
    connection: sqlite3.Connection, chunk_ids: list[str]
) -> dict[str, dict]:
    if not chunk_ids:
        return {}
    placeholders = ",".join("?" for _ in chunk_ids)
    rows = connection.execute(
        f"""
        SELECT
            c.chunk_id, c.doc_id, c.ord, c.heading_path, c.text,
            c.char_start, c.char_end, c.token_count,
            d.title, d.source_path, d.source_version, d.format,
            d.text AS document_text
        FROM chunks c
        JOIN documents d ON d.doc_id = c.doc_id
        WHERE c.chunk_id IN ({placeholders})
        """,
        chunk_ids,
    ).fetchall()
    return {row["chunk_id"]: dict(row) for row in rows}


def search_index(
    kb_dir: Path,
    query: str,
    *,
    limit: int = 6,
    mode: str = "bm25",
    embedder: Embedder | None = None,
    alpha: float = 0.5,
    candidate_k: int = 20,
) -> list[dict]:
    """Search chunks.

    ``mode="bm25"`` is the stable default. ``mode="hybrid"`` fuses BM25 and
    local-vector rankings with weighted RRF; it requires ``embedder`` and an
    index built with ``--embed``. ``score`` is lower-is-better for BM25 and
    higher-is-better for hybrid; read ``match_mode`` when in doubt.
    """
    if mode not in {"bm25", "hybrid"}:
        raise ValueError(f"未知检索模式：{mode}")

    index_path = (kb_dir / "index.sqlite").resolve()
    if not index_path.exists():
        raise FileNotFoundError(f"索引不存在：{index_path}（先运行 kb index）")

    connection = sqlite3.connect(index_path)
    connection.row_factory = sqlite3.Row
    try:
        if mode == "bm25":
            return _bm25_rows(connection, query, limit)

        if embedder is None:
            raise EmbeddingError("混合检索需要 Embedder 实例")
        if not 0.0 <= alpha <= 1.0:
            raise ValueError("hybrid_alpha 必须在 0 到 1 之间")

        candidate_k = max(candidate_k, limit)
        bm25_rows = _bm25_rows(connection, query, candidate_k)
        indexed_model = connection.execute(
            "SELECT value FROM meta WHERE key = 'embedding_model'"
        ).fetchone()
        indexed_model = indexed_model[0] if indexed_model else ""
        if indexed_model and indexed_model != embedder.model_id:
            raise EmbeddingIndexError(
                f"索引 embedding 模型为 {indexed_model}，当前为 {embedder.model_id}；"
                "请运行 kb index --embed 重建"
            )
        vectors = _load_vectors(connection)

        query_vector = _normalize(embedder.embed([query])[0])
        if not any(query_vector):
            raise EmbeddingError("查询向量为空")
        if any(len(vector) != len(query_vector) for _, vector in vectors):
            raise EmbeddingIndexError(
                "索引向量维度与当前 embedding 模型不一致；请重建索引"
            )

        vector_scores = [
            (chunk_id, sum(a * b for a, b in zip(query_vector, vector)))
            for chunk_id, vector in vectors
        ]
        vector_scores.sort(key=lambda item: item[1], reverse=True)
        vector_top = vector_scores[:candidate_k]

        fused: dict[str, dict] = {}
        for rank, row in enumerate(bm25_rows, start=1):
            chunk_id = row["chunk_id"]
            fused[chunk_id] = {
                "bm25_rank": rank,
                "hybrid_score": (1.0 - alpha) / (_RRF_K + rank),
            }
        for rank, (chunk_id, similarity) in enumerate(vector_top, start=1):
            entry = fused.setdefault(chunk_id, {"hybrid_score": 0.0})
            entry["vector_rank"] = rank
            entry["vector_score"] = similarity
            entry["hybrid_score"] = entry["hybrid_score"] + alpha / (_RRF_K + rank)

        details = _chunk_details(connection, list(fused.keys()))
        results: list[dict] = []
        for chunk_id, entry in fused.items():
            detail = details.get(chunk_id)
            if detail is None:
                continue
            detail.update(entry)
            detail["score"] = entry["hybrid_score"]
            detail["match_mode"] = "hybrid"
            results.append(detail)
        results.sort(key=lambda result: result["hybrid_score"], reverse=True)
        return results[:limit]
    finally:
        connection.close()
