# v0.3 混合检索与 Agent（0.3.0）

默认仍是 BM25；hybrid/agent 需显式开启，并先构建本地向量索引。

## 安装与建索引

```powershell
pip install -e ".[dev,api,retrieval]"
# 中国网络首次下载模型建议设置镜像；之后走本地缓存
$env:HF_ENDPOINT = "https://hf-mirror.com"
reviewpilot kb index --kb kb/demo --embed
```

首次会下载约 220MB 的本地 embedding 模型。向量索引与 BM25 在同一个 `index.sqlite` 中。

## 使用

```bash
reviewpilot check article.md --kb kb/demo --retrieval bm25    # 默认
reviewpilot check article.md --kb kb/demo --retrieval hybrid  # BM25 + 向量
reviewpilot check article.md --kb kb/demo --retrieval agent   # 多轮检索
```

- API：`POST /api/checks` 增加 `retrieval_mode`；`POST /api/kbs/{id}/index?embed=true` 构建向量索引。
- 前端：新增“检索模式”下拉、向量索引状态与“重建向量索引”按钮；未建向量索引时禁止选择 hybrid/agent。
- 索引没有向量时直接报错并提示重建，不静默回退。

## 配置

```yaml
retrieval:
  mode: bm25                 # bm25 | hybrid | agent
  embedding_model: sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
  top_k: 6
  candidate_k: 20
  hybrid_alpha: 0.3          # 向量权重；BM25 权重为 1-alpha
  agent_max_rounds: 2
  agent_max_queries: 3
  agent_max_chunks: 12
```

## 评测结果（2026-11-21）

| 模式 | 同义转述准确率 | 可判定→存疑 | 假支持 |
|---|---:|---:|---:|
| BM25 | 95.0% | 6.7%（1/15） | 0 |
| hybrid | 100.0% | 0.0% | 0 |
| agent | 100.0% | 0.0% | 0 |

同义转述集为 20 条 curated case（非人工盲标）；agent 平均 1.25 轮。200 条人工金标回归：

- BM25：假支持 0、未匹配支持 0，支持一致率 99.1%，冲突召回 98.0%。
- hybrid：假支持 0、未匹配支持 0，支持一致率 99.1%，冲突召回 96.0%；1 条被拆分的支持子句计入 `subclaim_support`。

详见 [ADR 0015](adr/0015-hybrid-retrieval.md)、[ADR 0016](adr/0016-controlled-retrieval-agent.md)、[转述评测](eval/v0.3-paraphrase-2026-11-21.md)、[hybrid 金标报告](eval/v0.3-hybrid-gold-2026-11-21.md)。

## 复现转述对比

```bash
.venv/Scripts/python scripts/paraphrase_eval.py \
  --kb kb/demo \
  --cases eval/paraphrase/cases.yaml \
  --modes bm25,hybrid,agent
```

该脚本会调用真实模型；hybrid/agent 需要已构建向量索引。
