# 技术栈、状态与开发

## 技术栈

### v1

| 层 | 选型 | 说明 |
|---|---|---|
| 运行时 | Python 3.13 | 本机已验证 3.13.15 |
| CLI | Typer + Rich | `reviewpilot` 控制台入口 |
| 配置 | Pydantic v2 + PyYAML | `reviewpilot.yaml` |
| 检索 | SQLite FTS5 + jieba；v0.3 可选本地向量混合 | BM25 默认；hybrid/agent 走本地 fastembed + SQLite 向量 + RRF，不上传 KB |
| 解析 | 自研 Markdown 块扫描器 + BeautifulSoup4 | Markdown 保留字符偏移；HTML 抽取规范化文本，原始文件保留审计 |
| 模型 | DeepSeek Responses API（openai SDK） | `deepseek-v4-pro` 判定/校验，`deepseek-flash` 抽取/检索式 |
| 测试 | pytest + respx | 单元测试不触网；respx mock HTTP |

### v2

- FastAPI 后端 + React / TypeScript / Vite 前端，复用同一判定引擎。
- 单进程作业队列、KB 白名单、默认只监听 `127.0.0.1`。

### v0.3

- 本地 fastembed 向量索引（SQLite BLOB）+ BM25 加权 RRF 混合检索。
- 可控 Agent 多轮检索：证据不足时自动生成新查询，全部轮次写入 trace。
- 默认 BM25 不变；hybrid/agent 需显式开启并先 `kb index --embed`。LangChain 仍未启用。

## 当前状态（v0.3.0）

CLI（`kb index` / `kb inspect` / `check` / `eval`）与 Web API / React + TypeScript 前端均可用；能力覆盖 manifest 校验、Markdown/HTML/TXT 解析、结构感知切块、SQLite FTS5 + jieba 索引、主张抽取与逐字锚定、单跳证据判定、三道闸门、`result.json` / `report.md` / `trace.jsonl`。

v0.3 增加本地向量混合检索与可控 Agent 多轮检索，默认仍为 BM25；M3 的 60 条与 v0.1 的 200 条金标均通过；v0.3 的同义转述对比完成（BM25 95%、hybrid/agent 100%）。FastAPI/前端、wheel/sdist 与全新 venv 验证已完成。结果见 [评测](evaluation.md) 与 [v0.1 评测记录](eval/v0.1.0-2026-11-15.md)。

## 路线图

| 版本 | 内容 |
|---|---|
| v0.1.0 | 200 条门槛通过；wheel/sdist 已发布 |
| v0.2.2 | FastAPI 后端 + React / TypeScript 前端已完成 |
| v0.3.0 | 本地向量混合检索 + 可控 Agent 多轮检索已完成；默认 BM25；LangChain 仍未引入 |
| 后续 | 多跳/跨文档综合、PDF/DOCX、HTML 文档站抓取、API 认证、持久化队列、批量审核、CI 门禁 |

## 开发

```text
ReviewPilot/
├── src/reviewpilot/       # 判定引擎与 CLI
├── src/reviewpilot_api/   # FastAPI 后端、作业队列、KB registry
├── web/                   # React + TypeScript + Vite 前端
├── tests/                 # pytest，默认不触网
├── docs/adr/              # 16 篇架构决策记录
├── docs/eval/             # 归档的评测报告
├── eval/gold/             # 200 条人工盲标金标
├── eval/paraphrase/       # 20 条同义转述 benchmark
├── examples/              # 可复现的 demo 文章
├── scripts/               # 盲标、转述评测脚本
├── kb/demo/               # 示例知识库
├── pyproject.toml
├── CHANGELOG.md
└── README.md
```

```text
src/reviewpilot/
├── cli.py           # Typer 入口
├── config.py        # Pydantic 配置模型与加载
├── eval.py          # M3 金标评测 harness
├── pipeline.py      # 端到端核验流水线
├── domain.py        # result.json 领域模型
├── llm/             # DeepSeek Responses API 适配器
├── ingest/          # Markdown/HTML/TXT 解析与 manifest
├── index/           # 切块、FTS5 索引与 BM25 检索
├── claims/          # 句子切分、主张抽取与逐字锚定
├── retrieve/        # embedding、混合检索与 Agent 查询规划
├── judge/           # 判定、独立校验、三道闸门
└── report/          # result.json / report.md / trace

src/reviewpilot_api/
├── main.py          # FastAPI 应用与路由
├── jobs.py          # 单进程作业队列
├── registry.py      # KB 白名单扫描与索引
└── schemas.py       # HTTP 请求/响应模型

web/
├── src/             # React 页面、API 客户端与样式
├── dist/            # 构建产物（由 FastAPI 托管；不提交）
└── package.json
```

> ADR 索引见 [架构决策记录（ADR）](adr/README.md)。
