# OpenTower 中文说明

[English](README.md)

OpenTower 不是一个固定写死的“游戏 + 金融 + 短剧”虚拟公司模板，而是一个可根据业务需求一键生成以 CLI 为核心的多智能体组织并让其运行的系统。

对外，它的产品叙事是“按你的要求，一键生成你的公司”；对内，它是一套用于生成、实例化、运行、检查和治理 Agent 公司的平台。当前仓库内置了游戏、金融、短剧三套高细节模板，作为第一批公司生成样板，而不是产品边界本身。

从仓库根目录即可直接运行 `python -m opentower_cli ...`。如果需要跑测试或使用脚本入口，建议先执行可编辑安装。

## 仓库定位

这个 checkout 应该被当成独立仓库副本使用，而不是一个要和别的同名仓库共享 Python package 命名空间的关联 checkout。`opentower_cli/` 下面这层 direct-run shim 会强制落到当前仓库自己的 `runtime/opentower_cli`，避免本地 command 和测试误导入到另一份同名仓库或旧版已安装包。

运行过程中产生的状态和证据仍然放在 `production/` 下，但 checkpoint、collaboration-kernel state、memory、transcript 以及本地 scratch 目录现在会被 ignore，避免运行残留长期占满 `git status`。

## 当前固定模板

- 游戏模板：覆盖制作、系统设计、经济设计、质量保障、遥测分析等角色
- 金融模板：覆盖宏观研究、行业研究、组合管理、风险控制、合规、交易执行等角色
- 短剧模板：覆盖世界观与剧情、剧本、对白、分集制作、后期、增长、受众分析等角色
- 总部治理：负责升级路径、跨部门协同、流程审计与高层决策

这些模板属于平台固定层中当前最成熟的三套高细节样板。生成出的公司实例会在此基础上做 family 选择、reference 匹配、skills 适配与运行时隔离，而不是直接复用一个 repo-global demo。

## 推荐阅读

- 项目总介绍：[docs/project-introduction-zh.md](docs/project-introduction-zh.md)
- 公司生成与 skills/tools 落地计划：[plans/opentower-company-generation-skills-tools-plan.md](plans/opentower-company-generation-skills-tools-plan.md)
- 公司生成与 RLCR 推进工作流：[plans/opentower-skills-tools-rlcr-workflow.md](plans/opentower-skills-tools-rlcr-workflow.md)
- 成果构想说明：[docs/opentower-outcome-concept-zh.md](docs/opentower-outcome-concept-zh.md)

## 仓库包含内容

- `agent_runtime/agents`：平台固定层角色母版
- `agent_runtime/skills`：平台固定层工作流技能母版
- `org/company.yaml`：平台固定层参考组织 seed
- `org/skills.yaml`：平台固定层参考 skill seed
- `agent_runtime/docs`：协同关系、升级路径、工作流说明等文档
- `runtime/opentower_cli`：CLI、交互式 terminal console 与 JSON API 运行时
- `tests`：配置、调度、入口与完整性校验测试

## 安装

```bash
python -m pip install -e .[dev]
```

## 交互式 Console

`opentower console` 现在是最适合在 terminal 里使用整个项目的统一入口。它在现有 CLI 之上增加了两种交互方式：

- slash 命令：例如 `/workflow --department game`、`/dispatch ...`
- 自然语言：把一句需求路由成一个真实存在的 CLI 子命令

```bash
# 启动 console
python -m opentower_cli console

# 启动时预设公司和 provider 默认值
python -m opentower_cli console --company-root companies/demo --provider openai-compatible --model gpt-4o-mini

# Windows 下一键启动，并在启动前选择 provider / model
.\opentower-console.bat
```

进入 console 后可以这样用：

```text
/commands
/show dispatch
/workflow --department game
/set company-root companies/demo
/set provider ollama
/set model qwen3:8b
为游戏部门设计一个单键街机循环并直接执行对应工作流
```

`opentower-console.bat` / `opentower-console.ps1` 会优先把当前仓库的 `runtime` 放到 `PYTHONPATH`，避免误用到系统里其他已安装的旧版 `opentower_cli`。如果你没有预先传 `--provider` / `--model`，启动脚本会先让你选择模型，再进入 console。

自然语言路由会使用当前配置的 Anthropic、Ollama 或 OpenAI-compatible provider。直接 slash 命令仍然会原样落到现有 CLI 子命令，所以即使你不想经过路由推断，也能完整操作项目功能。

更细的说明见 [docs/platform/interactive-console.md](docs/platform/interactive-console.md)。

Provider 选择、环境变量名、命令行覆盖和注入优先级见 [docs/platform/provider-configuration.md](docs/platform/provider-configuration.md)。

## JSON API

项目同时提供一个面向集成和自动化脚本的 JSON control plane server。

```bash
# 通过主 CLI 启动 API server
python -m opentower_cli serve-api --host 127.0.0.1 --port 8765

# 等价的模块入口
python -m opentower_cli.api_server --host 127.0.0.1 --port 8765
```

这个 API 已经覆盖 runtime regression suite 使用的关键生命周期能力，包括 discovery、blueprint 生成、实例化、dispatch、inspection、performance、reference 操作、reorg control、replay 和 resume。

## 功能总览

- 模板与实例生成：
  - `discover-architecture`
  - `create-company`
  - `instantiate-company`
  - `materialize-seed-instance`
- 运行与执行：
  - `console`
  - `dispatch`
  - `review-evidence`
  - `inspect-run`
- 治理与恢复：
  - `governance`
  - `propose-reorg`
  - `approve-reorg`
  - `apply-reorg`
  - `rollback-reorg`
  - `checkpoints`
  - `incidents`
  - `replay-checkpoint`
  - `resume-run`
- 观测与知识：
  - `budget`
  - `performance`
  - `memory`
  - `artifacts`
  - `references`
  - `show-reference`
  - `promote-reference`
- 集成与验证：
  - `serve-api`
  - `run-simulations`
  - `show-rollout-gates`
  - `activate-family`

## 常用命令

```bash
# 查看公司层级
python -m opentower_cli hierarchy

# 查看某个部门的角色
python -m opentower_cli agents --department game

# 查看某个部门的技能
python -m opentower_cli skills --department finance

# 查看某个部门的工作流
python -m opentower_cli workflow --department drama

# 进入统一交互入口
python -m opentower_cli console

# 启动 JSON control plane API server
python -m opentower_cli serve-api --host 127.0.0.1 --port 8765

# 发起一次工作流调度
python -m opentower_cli dispatch --department game --skill game-core-loop-spec --objective "Define loop spec"

# 通过已配置的模型 Provider 真正执行整条工作流
python -m opentower_cli dispatch --department game --skill game-core-loop-spec --objective "Define loop spec" --execute

# 校验 Humanize 计划输入输出路径
python -m opentower_cli humanize-validate-plan --draft plans/department-scaleup-draft.md --plan plans/department-scaleup-plan.md

# 检查 Claude Provider 就绪状态
python -m opentower_cli provider-status
```

## 输出说明

- `workflow` 会输出技能摘要、交接链路、升级路径、验收检查项
- `dispatch` 会输出运行编号、阶段、参与角色、交接链路、升级路径、验收检查项
- 调度日志会写入 `production/session-logs/`
- 当前活动会话会写入 `production/session-state/active.md`

## 验证方式

```bash
python -m pytest
python -m opentower_cli hierarchy
python -m opentower_cli workflow --department game
```

## 模型 Provider 选择与注入

OpenTower 当前支持三类 provider：

- `anthropic`
- `ollama`
- `openai-compatible`

可接受的别名：

- `anthropic`：也接受 `claude`
- `ollama`：也接受 `local`
- `openai-compatible`：也接受 `openai`、`compatible`、`openrouter`、`siliconflow`

哪些能力会实际用到 provider：

- `console` 里的自然语言路由
- `dispatch --execute`
- `replay-checkpoint --execute`
- `resume-run --execute`
- `provider-status`

哪些能力默认不依赖 provider：

- `hierarchy`
- `agents`
- `skills`
- `workflow`
- `budget`
- `memory`
- `artifacts`
- `performance`
- `references`
- `inspect-run`
- `checkpoints`
- `incidents`

### 方式一：环境变量注入

Anthropic：

```powershell
$env:OPENTOWER_MODEL_PROVIDER = "anthropic"
$env:ANTHROPIC_API_KEY = "your_key"
$env:OPENTOWER_CLAUDE_MODEL = "claude-sonnet-4-20250514"
python -m opentower_cli provider-status
```

Ollama：

```powershell
$env:OPENTOWER_MODEL_PROVIDER = "ollama"
$env:OPENTOWER_OLLAMA_BASE_URL = "http://localhost:11434"
$env:OPENTOWER_OLLAMA_MODEL = "qwen3:8b"
python -m opentower_cli provider-status
```

OpenAI-compatible：

```powershell
$env:OPENTOWER_MODEL_PROVIDER = "openai-compatible"
$env:OPENAI_API_KEY = "your_key"
$env:OPENTOWER_OPENAI_BASE_URL = "https://api.openai.com/v1"
$env:OPENTOWER_OPENAI_MODEL = "gpt-4o-mini"
python -m opentower_cli provider-status
```

关键环境变量：

- 全局 provider 选择：`OPENTOWER_MODEL_PROVIDER`
- Anthropic：
  - `OPENTOWER_ANTHROPIC_API_KEY` / `ANTHROPIC_API_KEY`
  - `OPENTOWER_ANTHROPIC_API_URL` / `ANTHROPIC_API_URL`
  - `OPENTOWER_CLAUDE_MODEL` / `ANTHROPIC_MODEL`
- Ollama：
  - `OPENTOWER_OLLAMA_MODEL` / `OLLAMA_MODEL`
  - `OPENTOWER_OLLAMA_BASE_URL` / `OLLAMA_BASE_URL`
  - `OLLAMA_API_KEY`
- OpenAI-compatible：
  - `OPENTOWER_OPENAI_MODEL` / `OPENAI_MODEL`
  - `OPENTOWER_OPENAI_BASE_URL` / `OPENAI_BASE_URL`
  - `OPENTOWER_OPENAI_API_KEY` / `OPENAI_API_KEY`

### 方式二：命令行临时注入

这些命令支持 `--provider`、`--model`、`--api-base-url`、`--api-key`：

- `console`
- `provider-status`
- `dispatch`
- `replay-checkpoint`
- `resume-run`

示例：

```powershell
python -m opentower_cli dispatch `
  --department game `
  --skill game-core-loop-spec `
  --objective "Design a loop" `
  --execute `
  --provider openai-compatible `
  --model gpt-4o-mini `
  --api-base-url https://api.openai.com/v1 `
  --api-key your_key
```

### 方式三：console 会话内注入

启动时注入：

```powershell
python -m opentower_cli console `
  --provider ollama `
  --model qwen3:8b `
  --api-base-url http://localhost:11434
```

进入 console 后动态修改：

```text
/set provider openai-compatible
/set model gpt-4o-mini
/set api-base-url https://api.openai.com/v1
/set api-key sk-...
/defaults
```

Windows 下还可以直接运行：

```powershell
.\opentower-console.ps1
```

它会在启动前提示你选择 provider、model，以及按需输入 base URL / API key。

### 覆盖优先级

生效顺序可以理解为：

1. 当前命令显式传入的 flags
2. console 会话默认值
3. `OPENTOWER_*` 环境变量
4. provider 自身兼容的环境变量
5. 内置默认值

更完整的 provider 文档见 [docs/platform/provider-configuration.md](docs/platform/provider-configuration.md)。

## 执行输出

使用 `--execute` 后，OpenTower 会：

- 读取当前 skill 和 agent 定义
- 按 `handoff_chain` 顺序串行执行多 agent 工作流
- 将完整转录写入 `production/session-transcripts/`
- 将最后一跳输出写入 `production/session-outputs/`
- 将执行元数据回写到 `production/session-logs/`

三部门统一执行示例：

```bash
python -m opentower_cli dispatch --department game --skill game-core-loop-spec --objective "设计一个单键街机小游戏核心循环" --execute
python -m opentower_cli dispatch --department finance --skill finance-risk-war-room --objective "针对集中持仓做一轮周度风险演练" --execute
python -m opentower_cli dispatch --department drama --skill drama-season-arc --objective "规划一个 12 集复仇题材短剧季弧" --execute
```

## 工作流使用建议

1. 如果想要对话式交互、slash 命令和会话级默认参数，先启动 `console`。
2. 再确定业务部门和目标。
3. 用 `workflow` 查看对应 skill 的阶段、交接链路和升级路径。
4. 用 `dispatch` 传入明确 objective。
5. 检查 `production/session-logs/` 下的结构化日志。
6. 通过 `production/session-state/active.md` 续接当前会话。

## 自洽性约束

- `console` 只是交互层，路由后的请求仍然会落到真实 CLI 子命令，不会绕过现有治理和审计链路
- `console` 里的自然语言依赖当前 provider；直接 slash 命令不需要额外路由步骤
- `serve-api` 暴露的是已经随项目交付的 JSON control plane，适合脚本化集成和自动化验证
- CLI 启动时会校验部门数量、技能元数据、角色文件、技能文件和关键文档是否齐全
- 每个部门当前都要求至少具备 8 个角色和 8 个技能
- `dispatch` 依赖完整的阶段、默认角色、交接链路、升级路径、验收项和输出定义
