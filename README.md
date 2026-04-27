# OpenTower

OpenTower 是一个多智能体公司平台单仓库：后端提供 Python 仓库，前端提供 Vite/React/Three 可视化控制台。

当前已具备游戏、影视、金融三大公司，公司实例拥有自己的总管、agents、skills、tools、运行事件和产出目录。

我们希望做到的是，一键生成并管理你的Agent公司。

## 目录结构

```text
backend/   Python CLI、HTTP API、运行时、测试、公司实例
frontend/  Vite + React + Three 可视化控制台
docs/      前后端集成、实时工作群、代码执行链路等说明
scripts/   根级开发和验证脚本
```

后端仍是唯一控制平面。前端不持有模型密钥，也不直接执行工具或写运行状态。

## 快速启动

启动后端 API：

```powershell
.\scripts\dev-backend.ps1
```

启动前端开发服务器：

```powershell
.\scripts\dev-frontend.ps1
```

前端默认把 `/api` 代理到：

```text
http://127.0.0.1:8765
```

## 模型配置

模型配置统一放在仓库根目录：

```text
auth.json
```

`auth.json` 已被忽略，不要提交。可从 `auth.example.json` 复制后填写。

当前支持：

- `anthropic`
- `ollama`
- `openai-compatible`

`deepseek`、`openrouter`、`siliconflow` 等作为 OpenAI-compatible 端点配置。选择哪个 provider 就只走哪个 provider；如果没连上，直接报错，不做隐式 fallback。

## 关键后端命令

```powershell
cd backend
python -m pip install -e ".[dev]"
python -m opentower_cli serve-api --host 127.0.0.1 --port 8765
python -m pytest -q tests
```

## 关键前端命令

```powershell
cd frontend
npm ci
npm run dev
npm run build
```

## HTTP API 契约

前端统一通过 `/api` 访问后端。关键接口包括：

- `GET /api/health`
- `GET /api/overview`
- `GET /api/companies?instances_only=1`
- `GET /api/model/status`
- `POST /api/model/test`
- `GET /api/operator`
- `POST /api/operator/chat`
- `POST /api/dispatch`
- `GET /api/runs/<run_id>`
- `GET /api/runs/<run_id>/events`
- `GET /api/runs/<run_id>/events/snapshot`
- `GET /api/outputs`
- `GET /api/outputs/summary`
- `POST /api/outputs/open-folder`
- `GET /api/budget`
- `POST /api/budget/update`
- `POST /api/budget/reset`

前端请求应走统一 client：

```text
frontend/src/api/client.ts
```

后端 LLM 调用应走统一 gateway：

```text
backend/runtime/opentower_cli/llm_gateway.py
```

## 验证

运行后端测试和前端构建：

```powershell
.\scripts\check-all.ps1
```

如果后端测试使用 WSL Python：

```powershell
.\scripts\check-all.ps1 -BackendInWsl
```

## 进一步阅读

- `backend/README_CN.md`
- `backend/docs/platform/provider-configuration.md`
- `docs/frontend-backend-integration.md`
- `docs/live-agent-workgroup-plan.md`
- `docs/agent-code-execution-loop-summary.md`
