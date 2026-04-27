# OpenTower 后端中文说明

[English](README.md)

OpenTower 是一个多智能体公司平台单仓库：后端提供 Python 仓库，前端提供 Vite/React/Three 可视化控制台。

当前已具备游戏、影视、金融三大公司，公司实例拥有自己的总管、agents、skills、tools、运行事件和产出目录。

我们希望做到的是，一键生成并管理你的Agent公司。

后端是整个平台的控制平面，负责公司生成、实例运行、模型调用、工作流执行、代码工具边界、运行事件、产出索引和治理数据。

前端可以展示和发起操作，但真实状态、模型配置、工具执行和文件系统访问都必须落在后端。

## 当前定位

OpenTower 不是固定行业 Demo，而是一套可生成和运行多智能体公司的平台。

当前仓库内置三类成熟公司样板：

- 游戏公司：制作、系统、经济、QA、遥测、代码实现等角色。
- 影视公司：故事、剧本、对白、分集制作、后期、增长、受众分析等角色。
- 金融公司：宏观、行业、组合、风控、合规、交易执行等角色。

这些公司用于验证平台能力。新增公司时，应复用同一套公司实例、总管、skills、tools、workflow、outputs 和 live events 机制。

## 后端目录

```text
backend/
├── agent_runtime/              # 平台固定层 agents、skills、docs、rules
├── docs/                       # 后端平台说明
├── org/                        # 公司/技能参考配置
├── plans/                      # 实施计划和历史方案
├── production/companies/       # 真实公司实例
├── runtime/opentower_cli/      # CLI、API、执行器和运行时核心
└── tests/                      # 回归测试
```

运行时 residue 例如 session logs、memories、collaboration kernel、runs、transcripts、outputs 默认被忽略，避免污染源码提交。

## 安装与启动

建议从 `backend/` 目录执行后端命令：

```powershell
cd backend
python -m pip install -e ".[dev]"
```

启动 HTTP API：

```powershell
python -m opentower_cli serve-api --host 127.0.0.1 --port 8765
```

启动交互式 console：

```powershell
python -m opentower_cli console
```

不传子命令时，`python -m opentower_cli` 也会进入 console。

## 模型配置

模型配置统一读取 monorepo 根目录：

```text
../auth.json
```

示例文件：

```text
../auth.example.json
```

推荐配置结构：

```json
{
  "active_provider": "deepseek",
  "providers": {
    "deepseek": {
      "type": "openai-compatible",
      "base_url": "https://api.deepseek.com/v1",
      "api_key": "your_key",
      "model": "deepseek-chat"
    },
    "ollama-local": {
      "type": "ollama",
      "base_url": "http://localhost:11434",
      "model": "qwen3:8b",
      "think": false
    },
    "anthropic": {
      "type": "anthropic",
      "api_key": "your_key",
      "model": "claude-sonnet-4-20250514"
    }
  }
}
```

原则：

- `active_provider` 只选择一个接入方式。
- 选择 API 就只走 API，选择 Ollama 就只走 Ollama。
- 配置缺失、模型不可用或服务不可达时直接报错。
- 不做 provider/model 隐式 fallback。
- HTTP API 和前端不接受 provider、model、base URL、API key 覆盖。

检查模型状态：

```powershell
python -m opentower_cli provider-status
```

HTTP 检查：

```text
GET  /api/model/status
POST /api/model/test
```

详细规则见：

```text
backend/docs/platform/provider-configuration.md
```

## 统一 LLM Gateway

后端 LLM 调用必须通过：

```text
runtime/opentower_cli/llm_gateway.py
```

该模块负责：

- 读取根 `auth.json`。
- 归一化 provider 名称和别名。
- 解析当前模型。
- 创建 Anthropic、Ollama 或 OpenAI-compatible client。
- 提供 `chat_completion` 给 operator、workflow 和 console 使用。
- 提供 `/model/status` 的状态 payload。

业务代码不要直接创建 provider client，也不要直接调用 `.create_message()`。这条约束用于避免模型入口分散、配置不一致和前端 400/502 难定位。

## 公司实例与 Reference Group

`OpenTower Reference Group` 是 repo-global 参考层，不是真实公司实例。真实公司位于：

```text
production/companies/<company-id>
```

前端选择公司时应使用：

```text
GET /api/companies?instances_only=1
```

这样不会把 repo-global reference group 展示为可对话公司。

## 公司总管

每个公司实例应拥有一个公司总管。总管的职责是做人类和多 agent 公司的桥梁：

- 接收用户自然语言需求。
- 追问缺失信息。
- 整理 MVP 范围、阶段目标、风险、验收标准。
- 生成待确认的 workflow/dispatch 建议。
- 监控运行状态，必要时请求用户决策。

自然语言路径必须由 LLM 总管理解，不再使用关键词规则路由兜底。只有 `/status`、`/agent`、`/run`、`/dispatch` 这类显式 `/` 命令走本地命令解析。若 LLM 不可用，自然语言请求直接报错并提示检查模型配置；不能静默切换到错误 workflow。

当用户意图明确时，总管应直接选择合适 workflow 并进入执行确认。当产出形态存在合理歧义时，总管应先让用户选择，例如：

- HTML 浏览器游戏。
- Python/Pygame 游戏。
- Markdown 方案文档。
- JSON 规格文件。
- 仓库代码 patch。

相关后端文件：

- `runtime/opentower_cli/company_operator.py`
- `runtime/opentower_cli/operator_brain.py`
- `runtime/opentower_cli/operator_contract.py`

相关 API：

```text
GET  /api/operator
POST /api/operator/chat
```

## 工作流与代码工具

普通工作流由 `workflow_executor.py` 执行。模型输出如果包含结构化 `opentower-actions`，后端会交给 `code_tool_executor.py` 执行。

代码工具边界包括：

- workspace 根路径检查。
- 敏感文件拒绝，例如 `auth.json`、`.env*`、密钥、证书、`.git`。
- 命令 allowlist。
- 超时限制。
- 输出截断。
- 变更文件统计。
- 工具 observation 回传给同一 agent。

代码能力按角色分配：

- 实现类角色可以读写、patch、运行允许的测试/build。
- reviewer/QA 类角色可以读 diff、运行测试、输出审查结论。
- 普通内容角色默认不获得写工具。

## 实时工作群

异步执行路径使用：

```text
POST /api/dispatch
```

请求中使用：

```json
{
  "execute": true,
  "async": true
}
```

后端返回 `run_id`、`job_id`、`events_url`、`snapshot_url`。

前端通过：

```text
GET /api/runs/<run_id>/events
GET /api/runs/<run_id>/events/snapshot
```

观察实时事件。事件包括：

- run queued/started/completed/failed
- agent turn started/completed
- tool action started/completed/failed
- token usage
- output preview
- artifact refs

当前 job registry 是轻量进程内实现。API 进程重启后，正在执行的 job 不保证恢复；已落盘事件和最终产物可继续查看。

## 产出目录

产出按公司隔离。前端“产出”窗口通过后端索引查询：

```text
GET /api/outputs
GET /api/outputs/summary
```

打开目录使用：

```text
POST /api/outputs/open-folder
```

后端只打开自己解析出的实例输出目录，不接受前端传任意本地路径。

## JSON API 常用接口

```text
GET  /health
GET  /overview
GET  /companies
GET  /company
GET  /agents
GET  /workflows
GET  /model/status
POST /model/test
GET  /operator
POST /operator/chat
POST /dispatch
GET  /runs/<run_id>
GET  /runs/<run_id>/events
GET  /runs/<run_id>/events/snapshot
GET  /outputs
GET  /outputs/summary
POST /outputs/open-folder
GET  /memory
GET  /budget
POST /budget/update
POST /budget/reset
GET  /artifacts
GET  /performance
GET  /references
```

前端经 Vite proxy 访问时在路径前加 `/api`。

## 常用 CLI

```powershell
# 查看组织结构
python -m opentower_cli hierarchy

# 查看部门 agent
python -m opentower_cli agents --department game

# 查看部门 skill
python -m opentower_cli skills --department game

# 查看 workflow
python -m opentower_cli workflow --department game

# 执行 workflow
python -m opentower_cli dispatch --department game --skill game-core-loop-spec --objective "设计一个单键街机循环" --execute

# 启动 API
python -m opentower_cli serve-api --host 127.0.0.1 --port 8765

# 检查 provider
python -m opentower_cli provider-status
```

## 验证

后端全量测试：

```powershell
python -m pytest -q tests
```

常用 targeted tests：

```powershell
python -m pytest -q tests/test_auth_runtime.py tests/test_company_operator.py tests/test_cli_runtime_api_and_rollout.py tests/test_interactive_console.py
```

如果只改文档，至少运行：

```powershell
git diff --check
```

## 当前已知问题

- 旧文档曾有编码乱码，正在逐步替换为 UTF-8 文档。
- 模型不可用时不会 fallback，这是有意设计。
- 异步 job registry 当前不是分布式队列。
- 前端构建可能出现 Vite large chunk warning，属于代码分割优化问题，不代表构建失败。
- 外部编码工具适配应作为工具 adapter 接入，不能绕过当前工具执行边界。

## 开发约束

- 新增 LLM 调用走 `llm_gateway.py`。
- 新增前端 API 请求走 `frontend/src/api/client.ts`。
- 前端不接触密钥。
- HTTP API 不接收 provider/model/key 覆盖。
- 真实公司列表默认使用 `instances_only=1`。
- 运行产物写实例 runtime，不写平台固定层。
- 新代码能力必须保留 path check、敏感路径拒绝、命令 allowlist、timeout 和事件审计。
