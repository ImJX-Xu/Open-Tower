# Agent 代码执行链路说明

## 目标

让 OpenTower 的公司员工不只产出设计文本，还能在受控边界内完成真实代码工作，例如读文件、写补丁、运行测试、检查 diff、做 code review。

模型不能直接拿到无限制 shell。正确链路是：

```text
模型提出结构化 action -> 后端工具边界执行 -> observation 回传模型 -> 继续迭代或 finalize
```

## 已实现范围

- 增加本地代码工具执行器，包含 workspace 根路径检查、敏感文件拒绝、命令 allowlist、timeout 和输出截断。
- 增加 `opentower-actions` 协议，用于模型请求结构化工具动作。
- 将 workflow turn 接入有界工具循环。
- 增加 `game-code-implementation` skill，用于显式代码实现工作流。
- 按角色自动分配代码工具 profile。
- 增加 code review 协议，支持 reviewer 输出 severity 标注和明确 verdict。
- 增加 `tool_action_started`、`tool_action_completed`、`tool_action_failed` live events。
- 前端 Agent 工作群小窗展示工具名称、状态、命令/路径摘要、changed files、耗时和输出 preview。
- 增加 runtime ignore 规则，避免 demo run artifacts 污染源码提交。

## 工具边界

允许的代码能力由后端控制：

- 读文件。
- 写文件或应用 patch。
- 查看 git status/diff/rev-parse。
- 运行允许的测试、lint、build 命令。

默认禁止：

- 访问 `auth.json`、`.env*`、key、cert 等敏感文件。
- 访问 `.git` 内部、虚拟环境、`node_modules`。
- 执行未列入 allowlist 的 shell 命令。
- 跳出配置的 workspace 根目录。

## 角色分配

- 实现类角色：可读、可写、可 patch、可运行允许的验证命令。
- reviewer/QA 角色：可读、可看 diff、可运行验证命令、可输出审查结论。
- 普通内容角色：默认只读或无代码工具。

## 事件与前端展示

工具动作会进入 live events：

- action started
- action completed
- action failed

前端工作群只展示摘要：

- tool name
- status
- command/path metadata
- changed file count
- duration
- output preview
- error summary

完整证据以 transcript、final output、tool evidence 和 artifact 文件为准。

## 验证

相关测试：

```text
tests/test_code_tool_executor.py
tests/test_workflow_code_actions.py
tests/test_live_events.py
```

常用验证：

```powershell
cd backend
python -m pytest -q tests/test_code_tool_executor.py tests/test_workflow_code_actions.py tests/test_live_events.py
```

## 已知后续

- 增加更清晰的 diff summary。
- 将 code review verdict 显示到前端工作群。
- 后续可接外部编码工具 adapter，但必须接在工具边界后面，不能绕开 `code_tool_executor.py`。
