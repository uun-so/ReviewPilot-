"""Retrieval modes and the optional multi-round retrieval agent.

``bm25`` and ``hybrid`` retrieve once and judge. ``agent`` additionally asks a
small flash model for paraphrased queries, re-judges after each round, and
only continues while the judge says the evidence is still insufficient. The
agent never verifies on its own; all verdicts still come from ``judge_claim``
and its evidence gates.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Sequence

from pydantic import BaseModel, ConfigDict, ValidationError

from reviewpilot.claims.anchor import AnchoredClaim
from reviewpilot.config import AppConfig
from reviewpilot.index.fts import search_index
from reviewpilot.judge.judge import ClaimOutcome, judge_claim
from reviewpilot.llm.provider import LLMError, LLMProvider
from reviewpilot.retrieve.embedder import Embedder, EmbeddingError

QUERY_INSTRUCTIONS = """\
你是检索查询规划器。你不核验主张，也不使用外部知识。
给定一条技术主张，生成 1-3 条用于在文档知识库中检索证据的短查询。
规则：
- 保留 API 名、版本号、数字和标识符原样。
- 可以加入同义转述、上位词、中英文对照。
- 不要回答问题，不要判断真假，不要引用知识库之外的事实。
- 只输出符合给定 JSON schema 的对象。
"""

FOLLOWUP_INSTRUCTIONS = """\
你是检索查询规划器。上一轮检索证据不足，你不核验主张。
根据主张、判定器给出的缺失原因、以及当前已见章节，生成 1-3 条新的检索查询，
专门寻找缺失证据。保留 API 名、版本号、数字和标识符原样；不要回答问题。
只输出符合给定 JSON schema 的对象。
"""


class QueryPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    queries: list[str]


@dataclass
class ClaimVerification:
    outcome: ClaimOutcome
    chunks: list[dict]
    events: list[dict]


def _validated_query_plan(
    provider: LLMProvider,
    *,
    model: str,
    instructions: str,
    payload: dict,
    usage: dict[str, int],
) -> QueryPlan | None:
    repair = instructions
    for attempt in range(2):
        data, call_usage = provider.complete_json(
            model=model,
            instructions=repair,
            input=json.dumps(payload, ensure_ascii=False, indent=2),
            schema=QueryPlan.model_json_schema(),
            schema_name="retrieval_queries",
            effort="none",
            max_output_tokens=512,
            temperature=0.0,
        )
        for key, value in call_usage.items():
            usage[key] = usage.get(key, 0) + value
        try:
            return QueryPlan.model_validate(data)
        except ValidationError:
            if attempt == 1:
                return None
            repair = (
                instructions
                + "\n上一次输出不符合 schema。请只返回符合 schema 的 JSON，不要解释。"
            )
    return None


def generate_queries(
    provider: LLMProvider,
    claim: str,
    *,
    model: str,
    max_queries: int,
    reason: str = "",
    headings: Sequence[str] = (),
    followup: bool = False,
) -> tuple[list[str], dict[str, int]]:
    usage: dict[str, int] = {}
    payload = {
        "claim": claim,
        "missing_reason": reason,
        "sections": list(headings),
    }
    plan = _validated_query_plan(
        provider,
        model=model,
        instructions=FOLLOWUP_INSTRUCTIONS if followup else QUERY_INSTRUCTIONS,
        payload=payload,
        usage=usage,
    )
    queries: list[str] = []
    if plan is not None:
        for query in plan.queries:
            cleaned = query.strip()
            if cleaned and cleaned not in queries:
                queries.append(cleaned)
            if len(queries) >= max_queries:
                break
    if not queries and not followup:
        queries = [claim]
    return queries, usage


def _merge_usage(target: dict[str, int], extra: dict[str, int]) -> None:
    for key, value in extra.items():
        target[key] = target.get(key, 0) + value


def _event(
    *,
    round_number: int,
    mode: str,
    queries: list[str],
    chunks: list[dict],
    outcome: ClaimOutcome,
) -> dict:
    return {
        "event": "retrieval_round",
        "round": round_number,
        "mode": mode,
        "queries": queries,
        "chunk_ids": [chunk["chunk_id"] for chunk in chunks],
        "verdict": outcome.verdict,
        "gates": outcome.gates,
    }


def verify_claim(
    provider: LLMProvider,
    claim: AnchoredClaim,
    kb_dir,
    config: AppConfig,
    embedder: Embedder | None = None,
) -> ClaimVerification:
    retrieval = config.retrieval
    mode = retrieval.mode

    if mode == "bm25":
        chunks = search_index(kb_dir, claim.quote, limit=retrieval.top_k)
        outcome = judge_claim(provider, claim, chunks, config.models)
        return ClaimVerification(
            outcome=outcome,
            chunks=chunks,
            events=[_event(round_number=1, mode=mode, queries=[claim.quote], chunks=chunks, outcome=outcome)],
        )

    if mode == "hybrid":
        if embedder is None:
            raise EmbeddingError("混合检索需要 Embedder 实例")
        chunks = search_index(
            kb_dir,
            claim.quote,
            limit=retrieval.top_k,
            mode="hybrid",
            embedder=embedder,
            alpha=retrieval.hybrid_alpha,
            candidate_k=retrieval.candidate_k,
        )
        outcome = judge_claim(provider, claim, chunks, config.models)
        return ClaimVerification(
            outcome=outcome,
            chunks=chunks,
            events=[_event(round_number=1, mode=mode, queries=[claim.quote], chunks=chunks, outcome=outcome)],
        )

    if mode != "agent":
        raise ValueError(f"未知检索模式：{mode}")
    if embedder is None:
        raise EmbeddingError("Agent 检索需要 Embedder 实例")

    queries, query_usage = generate_queries(
        provider,
        claim.quote,
        model=config.models.query,
        max_queries=retrieval.agent_max_queries,
    )
    if not queries:
        queries = [claim.quote]

    chunks_by_id: dict[str, dict] = {}
    events: list[dict] = []
    last_outcome: ClaimOutcome | None = None

    for round_number in range(1, retrieval.agent_max_rounds + 1):
        if round_number > 1:
            if last_outcome is None:
                break
            headings = sorted(
                {
                    chunk.get("heading_path", "")
                    for chunk in chunks_by_id.values()
                    if chunk.get("heading_path")
                }
            )
            queries, followup_usage = generate_queries(
                provider,
                claim.quote,
                model=config.models.query,
                max_queries=retrieval.agent_max_queries,
                reason=last_outcome.reason,
                headings=headings,
                followup=True,
            )
            _merge_usage(query_usage, followup_usage)
            if not queries:
                break

        for query in queries:
            results = search_index(
                kb_dir,
                query,
                limit=retrieval.top_k,
                mode="hybrid",
                embedder=embedder,
                alpha=retrieval.hybrid_alpha,
                candidate_k=retrieval.candidate_k,
            )
            for chunk in results:
                chunks_by_id.setdefault(chunk["chunk_id"], chunk)

        chunks = list(chunks_by_id.values())[: retrieval.agent_max_chunks]
        outcome = judge_claim(provider, claim, chunks, config.models)
        _merge_usage(outcome.usage, query_usage)
        events.append(
            _event(
                round_number=round_number,
                mode=mode,
                queries=queries,
                chunks=chunks,
                outcome=outcome,
            )
        )
        last_outcome = outcome
        if outcome.verdict != "uncertain":
            return ClaimVerification(
                outcome=outcome,
                chunks=chunks,
                events=events,
            )

    if last_outcome is None:  # defensive: never expected
        last_outcome = judge_claim(provider, claim, [], config.models)
    return ClaimVerification(
        outcome=last_outcome,
        chunks=list(chunks_by_id.values())[: retrieval.agent_max_chunks],
        events=events,
    )
