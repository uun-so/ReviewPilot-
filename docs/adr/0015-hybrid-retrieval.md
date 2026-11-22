# 0015. 本地向量索引与 BM25 混合检索

- 状态：已接受
- 日期：2026-11-21
- 关联：[0006](0006-retrieval-chunking.md)、[0011](0011-privacy-provider-boundary.md)、[0012](0012-output-contract.md)

## 背景

v0.2.2 只做 BM25 词法检索。同义转述、语义等价但用词不同的主张（例如“流处理器”对应 `StreamHandler`、“等待上限”对应 `timeout`）可能召回不到正确文档，产生不必要的「存疑」。v0.3 计划要求在不破坏闭世界与隐私边界的前提下，引入本地 embedding 与混合召回。

## 决策

1. **本地 embedding**：使用 `fastembed` 的 ONNX 模型 `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`（384 维），不调用云端 embedding。`fastembed` 作为可选 extra `[retrieval]`，BM25-only 安装保持轻量。
2. **索引**：SQLite 新增 `chunk_vectors(chunk_id, dim, vector BLOB)`；向量归一化后以 float32 存储。meta 记录 `embedding_model`、`embedding_dim`、`vector_count`。`kb index --embed` 构建；API `POST /api/kbs/{id}/index?embed=true`。
3. **混合排序**：BM25 与向量余弦分别取候选，再用加权 Reciprocal Rank Fusion 融合；默认 `hybrid_alpha=0.3`（BM25 权重 0.7，向量 0.3），`candidate_k=20`，最终 `top_k=6`。RRF 避免不同分数尺度直接相加。
4. **默认仍为 BM25**：`retrieval.mode=bm25` 是稳定默认；`hybrid` 必须显式开启。索引没有向量时直接报错并提示 `--embed`，不静默回退。
5. **可复现**：索引记录模型名与向量数；运行元数据记录检索模式与 embedding 模型。hybrid 查询会校验索引模型与当前 embedder 一致，不匹配或维度不一致直接报错，要求重建索引。模型更新后需要重建索引并重跑评测。
6. **评测**：新增 `eval/paraphrase/cases.yaml` 的同义转述集；当前 20 条 curated case 上，BM25 准确率 95%（1 条可判定→存疑），hybrid 100%（0 条），假支持均为 0。

## 备选方案

- **云端 embedding（Voyage/OpenAI 等）**：会把 KB 分片发给第三方，违背“不整库上传”；排除。
- **独立向量数据库（Qdrant/Chroma）**：本地单库场景增加服务与运维；SQLite BLOB + 余弦足够；排除。
- **sentence-transformers + torch**：质量选项更多，但依赖约 2GB，Windows 安装更重；fastembed 已覆盖当前需求。
- **纯 BM25**：同义转述召回不足，正是 v0.3 要解决的问题；保留为默认/回退模式。
- **简单分数归一化相加**：不同检索器分数尺度不稳定；RRF 更稳。

## 后果

- 首次 `--embed` 需要下载约 220MB 模型；中国网络需设置 `HF_ENDPOINT=https://hf-mirror.com`，之后走本地缓存。
- 混合模式要求重建索引；向量表与 BM25 在同一 SQLite 文件中，便于备份/迁移。
- `alpha` 是基于 20 条转述集的初始值；更大评测集可能需要调整，调整后必须重跑金标。
- 默认行为不变；不安装 `[retrieval]` 的用户仍可正常使用 CLI/API 的 BM25 模式。
