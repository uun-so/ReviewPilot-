# 0016. 可控多轮检索 Agent

- 状态：已接受
- 日期：2026-11-21
- 关联：[0002](0002-verdict-taxonomy.md)、[0004](0004-evidence-gates.md)、[0015](0015-hybrid-retrieval.md)、[0012](0012-output-contract.md)

## 背景

一次性检索在复杂主张上容易证据不足：初始查询只覆盖主张的部分措辞，judge 只能基于这一批片段判「存疑」。v0.3 计划要求增加一个轻量 Agent 决策层：判断证据是否充足、自动生成新检索词、可控多轮检索，同时保持默认稳定和闭世界约束。

## 决策

1. **Agent 模式显式开启**：`retrieval.mode=agent`；默认仍是 `bm25`。hybrid/agent 都需要已构建向量索引。
2. **查询规划**：`deepseek-flash` 只负责生成 1–3 条检索查询，初始轮基于主张生成；后续轮基于“judge 的缺失原因 + 已见章节”生成。它不核验主张，不使用外部知识给结论。
3. **多轮触发**：每轮用 hybrid 检索并调用既有 `judge_claim`；只有 judge 返回 `uncertain` 且未达 `agent_max_rounds`（默认 2）时才继续。`supported` / `conflict` 立即停止。
4. **受控预算**：`agent_max_queries`、`agent_max_chunks`、`agent_max_rounds` 均有上限；默认最多 2 轮、12 个块，避免成本与上下文失控。
5. **判定权不变**：所有结论仍来自 `judge_claim` + 三道证据闸门 + 独立 verifier；Agent 不直接给 verdict，也不绕过逐字校验。
6. **审计**：每轮的 `mode`、`queries`、`chunk_ids`、`verdict`、`gates` 写入 `trace.jsonl`；`result.json` 的 `run.retrieval.mode` 记录模式。
7. **闭世界**：查询规划器可以生成同义词/翻译查询，但 judge 只看到检索到的 KB 片段；任何证据不足仍降级存疑。

## 备选方案

- **始终开启 Agent**：成本和延迟不可控，且会改变默认稳定行为；排除。
- **独立的证据充足度模型**：多一次调用，且与 judge 语义重复；用 judge 的 uncertain 作为触发信号更简单。
- **不限制轮数**：容易成本失控与循环检索；排除。
- **让 Agent 直接判定**：绕过证据闸门，违背产品前提；排除。

## 后果

- Agent 模式更慢、调用更多；默认关闭，前端/CLI 显式选择。
- 如果 judge 因语义映射保守而持续 uncertain，Agent 只能改善召回，不能修复判定提示词；需要分别优化。
- trace 会记录完整查询链，便于复核“为什么多轮仍存疑”。
- 当前 20 条同义转述集上，agent 与 hybrid 均 100%，平均 1.25 轮；假支持 0。
