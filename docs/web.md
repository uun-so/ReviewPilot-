# Web API 与前端（0.3.0）

v2 提供 FastAPI 后端和 React / TypeScript / Vite 前端，复用同一判定引擎；CLI 行为不变。

## 启动

```powershell
pip install -e ".[dev,api]"
npm --prefix web install
npm --prefix web run build
reviewpilot-api
# 打开 http://127.0.0.1:8000
```

开发模式：

```powershell
reviewpilot-api                 # 后端 :8000
npm --prefix web run dev        # 前端 :5173，/api 代理到 :8000
```

如果 `web/dist` 不存在，FastAPI 仍可运行，根路径会提示先构建前端；API 文档在 `/docs`。

## 工作方式

- 前端只上传文章文本；知识库从服务端 `kb/` 白名单中选择，不能传任意路径。
- 后端单进程作业队列，一次只跑一个核验；每个作业内部并发默认 4。
- API Key 只在服务端 `.env`，不会下发到浏览器。
- 作业完成后可查看逐条结论、证据和未核验内容，并下载 `result.json` / `report.md`。
- 作业状态保存在内存中，完成后结果落在 `runs/`；重启服务后历史作业列表会清空，但磁盘结果仍在。

## API

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/api/health` | 版本、模型、Key 是否配置 |
| GET | `/api/kbs` | KB 列表、敏感级别、索引状态、向量数 |
| POST | `/api/kbs/{id}/index` | 重建 KB 索引；`?embed=true` 同时构建向量 |
| POST | `/api/checks` | 提交核验（`article_text` / `article_name` / `kb` / `allow_confidential` / `retrieval_mode`） |
| GET | `/api/jobs/{id}` | 作业状态与摘要 |
| GET | `/api/jobs/{id}/result` | 完整 `result.json` |
| GET | `/api/jobs/{id}/report` | `report.md` |
| GET | `/docs` | OpenAPI 文档 |

> 环境变量见 [使用与配置](usage.md#web-api-环境变量)；数据与部署安全边界见 [安全和许可](../README.md#安全和许可)。
