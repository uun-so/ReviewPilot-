# 使用与配置

> 安装与打包验证、知识库格式、配置、输出契约、模型与成本、已知局限。

## 安装、打包与验证

### 安装方式

- 从仓库开发安装：`pip install -e ".[dev]"`
- 带 API 依赖：`pip install -e ".[dev,api]"`
- 带本地向量检索：`pip install -e ".[dev,api,retrieval]"`
- 从构建好的 wheel 安装：`pip install dist/reviewpilot-0.3.0-py3-none-any.whl`
- wheel + API + 检索：`pip install "dist/reviewpilot-0.3.0-py3-none-any.whl[api,retrieval]"`

```bash
# macOS / Linux / Git Bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
# 编辑 .env，填入 DEEPSEEK_API_KEY
reviewpilot --help
pytest
```

### 用法

```bash
# 1. 校验 manifest 并重建索引
reviewpilot kb index --kb kb/demo

# 2. 核验一篇文章
reviewpilot check article.md --kb kb/demo --out runs

# 3. 跑金标集
reviewpilot eval --gold eval/gold --kb kb/demo
```

### 打包与发布

```bash
pip install -e ".[dev]"   # dev 依赖包含 build
python -m build
# dist/reviewpilot-0.3.0-py3-none-any.whl
# dist/reviewpilot-0.3.0.tar.gz
```

全新 venv 验证 wheel：

```powershell
python -m venv .venv-m4
.venv-m4\Scripts\python -m pip install dist\reviewpilot-0.3.0-py3-none-any.whl
.venv-m4\Scripts\reviewpilot --version
.venv-m4\Scripts\reviewpilot --help
```

已在全新 venv 验证：0.3.0 wheel + `[api]` 安装后 `reviewpilot --version`、`reviewpilot-api`、`/api/health` 和静态首页可用；源码 `pip install -e ".[dev]"` 后 56 项 Python 测试通过；前端 `npm --prefix web run test` 的 1 项回归测试通过。真实 API 端到端也已跑通（提交 → 轮询 → result/report）。

`kb index` / `kb inspect` / `check` / `eval` 均可用。`eval` 在任一 `human_verdict` 为空时仍会以退出码 3 拒绝运行。

## 知识库格式

```text
kb/<name>/
├── manifest.yaml          # 版本、来源、敏感级别
├── sources/               # Markdown / HTML / TXT 原文
│   ├── http-client.md
│   └── ...
└── index.sqlite           # 生成物；不提交到版本库
```

`manifest.yaml` 示例：

```yaml
name: python-http-demo
version: "2026.11"
effective_date: 2026-11-01
sensitivity: public          # public | internal | confidential
sources:
  - path: sources/http-client.md
    title: "http.client — HTTP protocol client"
    format: markdown          # markdown | html | text
    url: https://docs.python.org/3/library/http.client.html
    retrieved_at: 2026-11-14
    version: "3.13"           # 文档对应的软件/规范版本
    sha256: ""                 # 可选；填写后索引时校验
```

| 字段 | 必填 | 用途 |
|---|---|---|
| `name` / `version` | 是 | 运行记录与引用绑定；同一次运行只用一个版本 |
| `effective_date` | 是 | 时效判断与跨版本冲突标注 |
| `sensitivity` | 是 | `internal` / `confidential` 默认拒绝云端调用，需 `--allow-confidential` |
| `sources[].path` | 是 | 相对 KB 根目录的路径 |
| `sources[].version` | 建议 | 主张中出现版本号时用于匹配；缺失则相关主张更可能判为存疑 |
| `sources[].sha256` | 否 | 填写后索引时校验；不填则索引器计算并写入索引元数据 |

索引与 manifest 哈希绑定；重建索引是显式命令。引用中的字符偏移指向**规范化文本**（Markdown 原文或 HTML 抽取后的文本），不是原始 HTML 的 DOM 偏移。

## 配置

`reviewpilot.yaml`：

```yaml
kb: kb/demo
sensitivity: public
concurrency: 4

models:
  extraction: deepseek-flash
  query: deepseek-flash
  judge: deepseek-v4-pro
  verifier: deepseek-v4-pro
  judge_effort: none
  verifier_effort: low

report:
  annotated: true
```

环境变量：

| 变量 | 必填 | 说明 |
|---|---|---|
| `DEEPSEEK_API_KEY` | 是 | 只从环境读取，不写入 trace 或报告 |
| `DEEPSEEK_BASE_URL` | 否 | 默认 `https://api.deepseek.com`；代理场景才需要 |

有效敏感级别取 manifest 与配置中**更严格**的一方。`internal` / `confidential` 需要显式 `--allow-confidential` 才允许发送到云端。

### Web API 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `REVIEWPILOT_KB_ROOT` | `kb` | 扫描子目录中的 manifest |
| `REVIEWPILOT_RUNS_DIR` | `runs` | 作业输入与结果目录 |
| `REVIEWPILOT_WEB_DIST` | `web/dist` | 构建后的前端 |
| `REVIEWPILOT_HOST` / `REVIEWPILOT_PORT` | `127.0.0.1` / `8000` | 监听地址 |
| `DEEPSEEK_API_KEY` | — | 服务端模型 Key |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | 可选 API 地址 |

## 输出

每次运行写入 `runs/<run_id>/`：

| 文件 | 用途 |
|---|---|
| `result.json` | 规范输出；CI、评测、二次处理都以它为准 |
| `report.md` | 人读报告；按原句分组，附证据与未核验区 |
| `trace.jsonl` | 每次模型调用的输入摘要、用量、耗时、闸门结果；不包含 API Key |
| `article.md` | 原文副本；`--no-store-article` 时只保留哈希与主张 |

`result.json` 结构（v1.1）：

```json
{
  "schema_version": "1.1",
  "run": {
    "run_id": "20261114T120000Z-a1b2c3d4",
    "created_at": "2026-11-14T12:00:00Z",
    "article": {"path": "article.md", "sha256": "…", "char_count": 5231},
    "kb": {"name": "python-http-demo", "version": "2026.11", "manifest_sha256": "…"},
    "models": {"judge": "deepseek-v4-pro", "verifier": "deepseek-v4-pro", "judge_effort": "none", "verifier_effort": "low"},
    "retrieval": {"mode": "hybrid", "embedding_model": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"},
    "prompt_version": "2026-11-21.1",
    "code_version": "0.3.0"
  },
  "summary": {"claims_total": 42, "supported": 18, "conflict": 3, "uncertain": 21, "unverified": 7},
  "sentences": [
    {"sentence_id": "s1", "text": "…", "char_start": 0, "char_end": 42, "claim_ids": ["c1"]}
  ],
  "claims": [
    {
      "claim_id": "c1",
      "quote": "HTTPConnection 的默认超时是 30 秒",
      "char_start": 120,
      "char_end": 145,
      "sentence_ids": ["s1"],
      "verdict": "supported",
      "reason": "知识库文档明确写出默认值为 30 秒",
      "evidence": [
        {
          "doc_id": "doc-001",
          "doc_title": "http.client — HTTP protocol client",
          "source_path": "sources/http-client.md",
          "source_version": "3.13",
          "quote": "The default timeout is 30 seconds.",
          "char_start": 812,
          "char_end": 845,
          "relation": "supports",
          "used_for_verdict": true,
          "chunk_id": "sources/http-client.md#c0001"
        }
      ],
      "gates": {"schema": "pass", "quote": "pass", "entailment": "pass"},
      "usage": {"input_tokens": 3100, "output_tokens": 280}
    }
  ],
  "unverified": [
    {"sentence_id": "s9", "text": "我认为这是最好的方案。", "reason": "opinion"}
  ]
}
```

字段约定：

- `verdict`：`supported` / `conflict` / `uncertain`。
- `relation`：`supports` / `contradicts`。
- `used_for_verdict=false` 的证据仅用于展示（例如跨文档的支持线索），不参与判定。
- `chunk_id`：证据来源的检索块标识，便于在 `trace.jsonl` 与 KB 索引之间回溯。
- `unverified.reason`：`opinion` / `prediction` / `definition` / `rhetoric` / `code` / `other`。
- `gates`：`pass` / `fail`；任一 `fail` 时 `verdict` 必须是 `uncertain`。
- 字符偏移是 Python 字符串下标，指向规范化文本。

退出码：

| 码 | 含义 |
|---:|---|
| 0 | 无存疑、无冲突（全部支持或未核验） |
| 1 | 存在存疑 |
| 2 | 存在与证据冲突 |
| 3 | 运行错误（配置、解析、API、权限等） |
| 4 | 未抽取到任何可判定主张 |

## 模型与成本

| 角色         | 模型                | 思考模式   | 说明                          |
| ---------- | ----------------- | ------ | --------------------------- |
| 主张抽取 / 检索式 | `deepseek-flash`  | `none` | 快、便宜；只输出原文片段与关键词            |
| 判定         | `deepseek-v4-pro` | `none` | temperature=0；只看到检索到的 KB 片段 |
| 独立校验       | `deepseek-v4-pro` | `low`  | 只看到主张与引用片段；与判定不一致即存疑        |

按 2,000 词、约 80 条主张、每条 6 个证据块估算，默认配置约 **$0.4–0.5/篇**（非高峰），高峰约翻倍。仓库内 8 条主张的 demo 真实运行消耗约 11k input / 2k output tokens，按非高峰价、全部按 Pro 上限计算约 **$0.01**。没有 Batch API；目录批处理靠并发（默认 4；低余额账户的并发上限可能只有 5，充值后可调高；官方账户上限 Flash 2500 / Pro 500）。高峰为 UTC 周一至周五 01:00–04:00、06:00–10:00（北京时间工作日 09:00–12:00、14:00–18:00），其余时间半价。

模型 ID 可能被供应商静默更新；运行元数据会记录供应商返回的模型标识，模型更新后需要重跑评测。详见 [ADR 0007](adr/0007-deepseek-api-model-tiering.md)。

v0.3 的 embedding 在本机计算，不产生额外 API 费用；Agent 模式会额外调用 flash 做查询规划，并最多进行 2 轮判定/校验，成本和延迟高于默认 BM25。默认 BM25 的成本不变。

## 局限

- **闭世界**：KB 未覆盖的真实主张也会标「存疑」；这是设计选择，不是 bug。
- **单跳**：跨文档综合在 v1 中不启用。
- **结构内容不核验**：标题和代码块不进入句子切分；只核验正文、列表和表格中的自然语言主张。
- **模型输出围栏**：模型偶尔会在 `json_schema` 模式下仍包一层 Markdown 代码围栏。provider 会在解析前剥离围栏，但随后仍走严格 schema 与证据闸门，不放宽结论。
- **HTML 偏移**：引用指向抽取后的规范化文本，不是原始 DOM。
- **中文分词**：jieba 可能切碎英文标识符；检索式抽取会保留 API 名、版本号、数字的原样形式。
- **向量索引依赖**：首次 `kb index --embed` 需下载约 220MB 本地 embedding 模型；国内网络建议 `HF_ENDPOINT=https://hf-mirror.com`；换模型必须重建索引。
- **hybrid alpha**：默认 0.3 基于 20 条 curated 转述集；扩大到更大/更真实的数据集后可能需要重新调参。
- **Agent 成本**：显式开启；额外查询规划与多轮判定/校验会增加延迟和模型调用，不适合默认全量开启。
- **转述 benchmark**：20 条 curated case，不是人工盲标金标；不能替代 200 条门槛。
- **金标规模**：200 条金标的统计置信度仍有限；更大规模（尤其是真实文章）需后续扩充。
- **数据使用**：DeepSeek API 可能将输入用于训练；机密语料需显式覆盖或改用未来的本地 provider。
