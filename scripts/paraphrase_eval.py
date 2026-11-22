"""Compare BM25 / hybrid / agent retrieval on paraphrased claims.

This benchmark is curated (not blind) and relative to ``kb/demo``. It reports
the false-support count and the "decidable -> uncertain" false-positive rate,
which is the metric v0.3 is trying to improve.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml
from dotenv import load_dotenv

from reviewpilot.claims.anchor import AnchoredClaim
from reviewpilot.config import AppConfig, RetrievalConfig
from reviewpilot.index.fts import build_index, inspect_index
from reviewpilot.llm.provider import DeepSeekProvider
from reviewpilot.retrieve.embedder import FastEmbedder
from reviewpilot.retrieve.service import verify_claim

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CASES = ROOT / "eval" / "paraphrase" / "cases.yaml"


def _ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def _run_mode(mode: str, cases: list[dict], kb_dir: Path, provider, embedder):
    config = AppConfig(
        kb=kb_dir,
        # Strict top-1 forces the ranking itself to matter; with only 6 chunks
        # the default top-6 would return the whole KB for every query.
        retrieval=RetrievalConfig(mode=mode, top_k=1, candidate_k=6),
    )
    results = []
    for case in cases:
        claim = AnchoredClaim(
            sentence_id=str(case["id"]),
            quote=str(case["claim"]),
            char_start=0,
            char_end=len(str(case["claim"])),
        )
        started = time.perf_counter()
        verification = verify_claim(
            provider,
            claim,
            kb_dir,
            config,
            embedder if mode != "bm25" else None,
        )
        elapsed = time.perf_counter() - started
        results.append(
            {
                "id": case["id"],
                "claim": case["claim"],
                "expected": case["expected"],
                "verdict": verification.outcome.verdict,
                "reason": verification.outcome.reason,
                "rounds": len(verification.events),
                "queries": sum(
                    len(event.get("queries", []))
                    for event in verification.events
                ),
                "elapsed_seconds": round(elapsed, 2),
            }
        )

    total = len(results)
    correct = sum(1 for item in results if item["verdict"] == item["expected"])
    expected_supported = [item for item in results if item["expected"] == "supported"]
    expected_conflict = [item for item in results if item["expected"] == "conflict"]
    decidable = [
        item for item in results if item["expected"] in {"supported", "conflict"}
    ]
    return {
        "mode": mode,
        "total": total,
        "correct": correct,
        "accuracy": _ratio(correct, total),
        "false_support": sum(
            1
            for item in results
            if item["expected"] != "supported" and item["verdict"] == "supported"
        ),
        "decidable_false_uncertain": sum(
            1 for item in decidable if item["verdict"] == "uncertain"
        ),
        "decidable_false_uncertain_rate": _ratio(
            sum(1 for item in decidable if item["verdict"] == "uncertain"),
            len(decidable),
        ),
        "supported_agreement": _ratio(
            sum(
                1
                for item in expected_supported
                if item["verdict"] == "supported"
            ),
            len(expected_supported),
        ),
        "conflict_recall": _ratio(
            sum(
                1
                for item in expected_conflict
                if item["verdict"] == "conflict"
            ),
            len(expected_conflict),
        ),
        "avg_rounds": _ratio(
            sum(item["rounds"] for item in results), total
        ),
        "avg_queries": _ratio(
            sum(item["queries"] for item in results), total
        ),
        "results": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--kb", default="kb/demo")
    parser.add_argument("--cases", default=str(DEFAULT_CASES))
    parser.add_argument("--modes", default="bm25,hybrid,agent")
    parser.add_argument("--out", default="eval/runs")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    kb_dir = (ROOT / args.kb).resolve()
    cases_doc = yaml.safe_load(Path(args.cases).read_text(encoding="utf-8"))
    cases = cases_doc["cases"]

    modes = [mode.strip() for mode in args.modes.split(",") if mode.strip()]
    embedder = FastEmbedder() if any(mode != "bm25" for mode in modes) else None
    if any(mode != "bm25" for mode in modes):
        inspection = inspect_index(kb_dir)
        if inspection.vectors == 0:
            print("索引缺少向量，正在构建…")
            build_index(kb_dir, embedder=embedder)

    provider = DeepSeekProvider()
    reports = [
        _run_mode(mode, cases, kb_dir, provider, embedder) for mode in modes
    ]

    now = datetime.now(timezone.utc)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    payload = {
        "created_at": now.isoformat(timespec="seconds"),
        "kb": str(kb_dir),
        "cases": len(cases),
        "modes": reports,
    }
    (out_dir / f"paraphrase-{stamp}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    decidable_total = sum(
        1 for case in cases if case["expected"] in {"supported", "conflict"}
    )
    lines = [
        "# v0.3 同义转述检索评测",
        "",
        f"- created_at：{payload['created_at']}",
        f"- cases：{len(cases)}",
        "",
        "| mode | accuracy | 假支持 | 可判定→存疑 | 支持一致率 | 冲突召回 | 平均轮数 | 平均查询数 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for report in reports:
        lines.append(
            f"| {report['mode']} | {report['accuracy']:.1%} | "
            f"{report['false_support']} | "
            f"{report['decidable_false_uncertain']}/{decidable_total} "
            f"({report['decidable_false_uncertain_rate']:.1%}) | "
            f"{report['supported_agreement']:.1%} | "
            f"{report['conflict_recall']:.1%} | "
            f"{report['avg_rounds']:.2f} | {report['avg_queries']:.2f} |"
        )
    lines.extend(
        [
            "",
            "> 这是 curated paraphrase benchmark，不是人工盲标金标；标签只相对于 kb/demo。",
            "",
        ]
    )
    (out_dir / f"paraphrase-{stamp}.md").write_text(
        "\n".join(lines), encoding="utf-8"
    )

    for report in reports:
        print(
            f"{report['mode']}: accuracy={report['accuracy']:.1%}, "
            f"false_support={report['false_support']}, "
            f"decidable_false_uncertain={report['decidable_false_uncertain']} "
            f"({report['decidable_false_uncertain_rate']:.1%}), "
            f"supported={report['supported_agreement']:.1%}, "
            f"conflict={report['conflict_recall']:.1%}, "
            f"rounds={report['avg_rounds']:.2f}"
        )
    print(f"report: {out_dir / f'paraphrase-{stamp}.md'}")


if __name__ == "__main__":
    main()
