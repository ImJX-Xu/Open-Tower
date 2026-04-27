# OpenTower Bootstrap Implementation Plan

## Goal Description

在 `D:\Code\OpenTower` 构建 OpenTower 的首阶段平台底座与首批高细节公司模板。这个阶段的目标不是把项目定义成固定三业务虚拟公司，而是先沉淀一套可根据业务需求生成公司并通过 CLI 运行的多智能体平台；游戏、金融、短剧只是当前第一批模板。

## Acceptance Criteria

- AC-1: 项目必须包含当前采用的 agent-runtime 目录约定与配置文件（`AGENT_GUIDE.md`, `agent_runtime/agents`, `agent_runtime/skills`, `agent_runtime/rules`, `agent_runtime/docs`, `org/`）。
  - Positive Tests (expected to PASS):
    - `Get-ChildItem` 可看到上述目录和文件。
  - Negative Tests (expected to FAIL):
    - 缺失任一核心目录时，执行结构检查脚本失败。

- AC-2: 三部门层级必须在配置中明确，并可被 CLI 读取展示。
  - Positive Tests (expected to PASS):
    - `python -m opentower_cli hierarchy` 输出总部层、部门负责人层、专家执行层与三部门。
  - Negative Tests (expected to FAIL):
    - 配置中删除任一部门后，`skills --department <removed>` 报错。

- AC-3: 每个部门至少 3 个 skill，并可通过 dispatch 调度。
  - Positive Tests (expected to PASS):
    - `dispatch --department drama --skill pilot-pack ...` 生成 session log。
  - Negative Tests (expected to FAIL):
    - 部门与 skill 不匹配时，dispatch 返回错误。

- AC-4: CLI 必须提供 humanize 计划校验入口并成功调用脚本。
  - Positive Tests (expected to PASS):
    - `humanize-validate-plan --draft ... --plan ...` 返回 `VALIDATION_SUCCESS`。
  - Negative Tests (expected to FAIL):
    - draft 路径不存在时返回非零状态码。

- AC-5: 必须包含自动化测试并通过。
  - Positive Tests (expected to PASS):
    - `pytest` 通过（至少覆盖配置加载与 dispatch 日志）。
  - Negative Tests (expected to FAIL):
    - 破坏 `org/skills.yaml` 后，加载测试失败。

## Path Boundaries

### Upper Bound (Maximum Scope)

- 覆盖完整三层智能体文档、部门 skill 定义、CLI 调度与 humanize 命令包装。
- 提供可复用的日志与会话状态输出。

### Lower Bound (Minimum Scope)

- 至少具备：层级配置、部门 skill 配置、CLI 的 `hierarchy/skills/dispatch`、基础测试。

### Allowed Choices

- Can use:
  - Python 3.11+
  - YAML 配置
  - argparse CLI
  - humanize shell scripts
- Cannot use:
  - GUI 前端
  - 与本任务无关的外部服务依赖

## Feasibility Hints and Suggestions

- 用 `org/company.yaml` + `org/skills.yaml` 做单一数据源。
- CLI 优先实现可验证命令，再扩展 humanize wrapper。
- humanize 在 Windows 下统一使用 `/mnt/<drive>/...` 路径转换。

## Dependencies and Sequence

### Milestones

1. Milestone 1: 架构骨架与配置
   - Phase A: 创建 `agent_runtime` 与 `org` 目录
   - Phase B: 填充 agents/skills/rules/docs

2. Milestone 2: CLI 运行时
   - Phase A: 配置加载
   - Phase B: hierarchy/skills/dispatch 命令
   - Phase C: humanize 命令包装

3. Milestone 3: 质量闭环
   - Phase A: 添加 pytest
   - Phase B: 跑验证命令与修复
   - Phase C: 输出交付说明

## Task Breakdown

| Task ID | Description | Tag | Owner | Depends On |
|---|---|---|---|---|
| T1 | 初始化目录骨架与基础文档 | coding | claude | - |
| T2 | 编写三部门组织与 skill YAML | coding | claude | T1 |
| T3 | 编写 agents 与 rules 文件 | coding | claude | T1 |
| T4 | 实现 CLI 配置加载与调度 | coding | claude | T2 |
| T5 | 接入 humanize validate/setup/gate | coding | claude | T4 |
| T6 | 执行 humanize 计划校验并记录结果 | analyze | codex | T5 |
| T7 | 编写并执行 pytest | coding | claude | T4 |
| T8 | Debug 编码/路径问题并回归验证 | coding | claude | T5,T7 |

## Claude-Codex Deliberation

- 对于 shell 路径与编码问题，优先采用最小改动修复（路径映射、输出编码兼容）。
- 保持 `org/*.yaml` 作为唯一事实来源，避免 CLI 内硬编码结构。

## Pending User Decisions

- 是否需要在下一轮扩展更多部门或引入 GUI。
- 是否需要将 RLCR 作为默认强制流程。

## Implementation Notes

- 代码中不引入 `AC-`、`Milestone` 等计划术语常量。
- 所有运行日志写入 `production/session-logs/`。
- 保持 CLI 输出简洁，便于脚本化调用。
