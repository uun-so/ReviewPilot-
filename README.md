# ReviewPilot

**给技术编辑、AI 内容团队和研发的文章核验工具**：发布前把 AI 写的技术文章交给它，对照你指定的知识库逐句核验，给出 **支持 / 与证据冲突 / 存疑 / 未核验** 四类结论，并附知识库逐字引用。不替模型猜，也不让模型凭内部知识给结论。

**怎么用**：资料放进知识库（Markdown / HTML / TXT）→ 用 CLI 或 Web 上传/粘贴文章 → 拿到逐句核验报告（`report.md` / `result.json` / `trace.jsonl`）；有冲突时退出码为 2，可接入 CI。

[快速开始](#快速开始) · [它保证什么](#它保证什么) · [它不保证什么](#它不保证什么) · [能做什么](#能做什么) · [安全和许可](#安全和许可) · [文档](#文档)

> 200 条人工盲标门槛：假支持 0 · 支持一致率 99.1%（114/115） · 冲突召回 98.0%（49/50） · 证据逐字有效 100%（180/180）
> 
> 同义转述 20 条对照：BM25 95% → hybrid / agent 100%。评测记录：[v0.1 金标](docs/eval/v0.1.0-2026-11-15.md) · [v0.3 转述](docs/eval/v0.3-paraphrase-2026-11-21.md)

![ReviewPilot 核验报告示例：examples/demo-article.md 的真实运行输出（report.md 节选，含支持 / 冲突 / 存疑三类结论）](docs/assets/report-demo.png)

## 快速开始

前置：Python 3.13、DeepSeek API Key。

```powershell
# Windows PowerShell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
copy .env.example .env
# 编辑 .env，填入 DEEPSEEK_API_KEY

reviewpilot kb index --kb kb/demo
reviewpilot check examples/demo-article.md --kb kb/demo --out runs
```

macOS / Linux 命令见 [安装、打包与验证](docs/usage.md#安装打包与验证)。

`examples/demo-article.md` 故意包含四类内容：可被 KB 支持的主张、与 KB 明确冲突的主张、KB 未覆盖的主张、以及一条主观观点。运行后查看 `runs/<run_id>/report.md`；存在冲突时退出码为 2。

## 它保证什么

- 每条 支持 结论都必须附知识库中的**逐字引用**；引用必须能在源文档中定位，不能由模型改写。
- 每条 支持 或 冲突 结论都必须通过三道闸门：schema 校验、逐字引用校验、独立校验。任何一道失败，结论降级为**存疑**。
- 结论可复现：运行记录文章哈希、KB manifest 版本与哈希、模型配置、提示词版本和代码版本。
- 知识库之外的内容不会被模型内部知识补全；检索不到就输出**存疑**，而不是猜。

## 它不保证什么

- **不保证知识库本身正确。** 它保证的是**相对于这个 KB 的证据链完整**，不是绝对真理。
- **不执行代码。** 代码块不运行、不 lint、不判断能否编译；只核验自然语言中关于代码行为的主张。
- **v1 不做跨文档综合。** 需要两篇以上文档才能推出的主张，会标为**存疑**，原因写明 跨文档综合未启用 。
- **不是通用事实核查器。** 换知识库之前，覆盖范围就是那个知识库的范围。
- **不承诺云端数据不被用于训练。** 默认使用 DeepSeek API；其隐私政策允许用输入/输出改进模型，未提供零数据保留选项。公开内容默认放行，内部/机密语料必须显式覆盖（见 [ADR 0011](docs/adr/0011-privacy-provider-boundary.md)）。

## 能做什么

- **逐句核验一篇 AI 写的技术文章**：对照指定知识库给每条可判定主张下结论——**支持 / 与证据冲突 / 存疑 / 未核验**；每条都写明理由，无证据或闸门失败一律降级为存疑。
- **换成你自己的知识库**：Markdown / HTML / TXT 源文件 + `manifest.yaml`（版本、生效日期、敏感级别）；闭世界检索，知识库没写的内容不会被模型内部知识补上。
- **三种检索模式**：默认 BM25（SQLite FTS5 + jieba），可选 hybrid（本地向量 + BM25 加权 RRF）与受控多轮检索 Agent；后两者需先构建向量索引。
- **可接进 CI 的 CLI**：`reviewpilot kb index` / `kb inspect` / `check` / `eval`；退出码区分结论（0 无存疑无冲突、1 有存疑、2 有冲突、3 运行错误、4 无可判定主张），每次运行落盘 `result.json`、`report.md`、`trace.jsonl`。
- **Web 原型**：FastAPI 后端 + React / TypeScript 前端，上传文章、选知识库、查看逐条结论与证据并下载结果，默认只监听 `127.0.0.1`。
- **可复现评测**：`reviewpilot eval --gold eval/gold --kb kb/demo` 重跑 200 条人工盲标金标；`scripts/paraphrase_eval.py` 复现 20 条同义转述对照。

## 安全

**安全边界**

- 默认只监听 `127.0.0.1`，没有账号体系，**不要直接暴露到公网**；远程访问需先加认证或反向代理（[ADR 0013](docs/adr/0013-web-api-job-model.md)）。
- `DEEPSEEK_API_KEY` 只从环境变量读取，不写入 `trace.jsonl`、报告或日志，也不会下发到浏览器。
- Web 端只上传文章文本；知识库只能从服务端 `kb/` 的白名单中选择，不能传任意路径。
- 数据边界：文章全文与检索片段会发送到 DeepSeek API，其政策允许用输入/输出改进模型、未提供零数据保留；`internal` / `confidential` 知识库默认拒绝云端调用，需 `--allow-confidential`（CLI）或显式勾选（Web）才运行；`--no-store-article` 可不落盘文章原文（Web API 暂无该开关）。见 [ADR 0011](docs/adr/0011-privacy-provider-boundary.md)。
- 本地向量检索的 embedding 在本机计算，不上传知识库；首次使用需下载约 220MB 模型。


## 文档

| 文档 | 内容 |
|---|---|
| [工作流程与结论标签](docs/how-it-works.md) | 原子主张与逐字锚点、三道闸门；支持 / 存疑 / 与证据冲突 / 未核验的判定标准 |
| [使用与配置](docs/usage.md) | 安装与打包验证、知识库格式、配置、输出契约与退出码、模型与成本、已知局限 |
| [评测与结果](docs/evaluation.md) | 200 条盲标与 20 条同义转述的金标门槛、逐项指标与原始报告 |
| [Web API 与前端](docs/web.md) | FastAPI 接口、单进程作业模型、React / TypeScript 前端启动方式 |
| [v0.3 混合检索与受控 Agent](docs/retrieval.md) | 本地向量 + BM25 混合检索、多轮查询规划与上限配置、评测结果 |
| [技术栈、状态与开发](docs/architecture.md) | 技术栈、当前状态、路线图、目录结构 |
| [架构决策记录（ADR）](docs/adr/README.md) | 16 篇架构决策与取舍 |
| [产品需求文档](docs/PRD.md) · [竞品分析](docs/competitor-analysis.md) · [评测原始记录](docs/eval/) | 背景材料 |
