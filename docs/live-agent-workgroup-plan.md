# Agent 工作群实时小窗实现说明

## 目标

Agent 工作群小窗用于让用户实时观察多 agent workflow 的执行过程，包括 agent 状态、模型、token 用量、工具动作、产出预览和最终结果。

它不是聊天模拟器，而是后端真实运行事件的可视化窗口。

## 用户体验

前端保持 HUD 小窗风格：

- 用户从公司总管或其他入口触发执行。
- 工作群显示当前 run。
- 每个 agent 的 turn 和工具动作按时间线出现。
- token、状态、错误和产出 preview 实时更新。
- 用户可跳转查看 run 或打开产出目录。

## 后端实现

关键文件：

```text
backend/runtime/opentower_cli/live_events.py
backend/runtime/opentower_cli/live_runs.py
backend/runtime/opentower_cli/workflow_executor.py
backend/runtime/opentower_cli/code_tool_executor.py
backend/runtime/opentower_cli/api_server.py
```

核心结构：

- `RunEvent`：单条运行事件。
- `RunEventStore`：事件内存缓存 + JSONL 落盘。
- `RunJobRegistry`：轻量异步 job registry。
- `progress_callback`：workflow 执行器向事件系统输出进度。

当前 job registry 是进程内实现。API 进程重启后，不保证恢复正在执行的 job；但已落盘事件、transcript 和 outputs 仍可检查。

## 事件类型

典型事件包括：

- `run_queued`
- `run_started`
- `dispatch_completed`
- `turn_started`
- `turn_completed`
- `tool_action_started`
- `tool_action_completed`
- `tool_action_failed`
- `run_completed`
- `run_failed`
- `heartbeat`

事件字段包括：

- `run_id`
- `sequence`
- `timestamp_utc`
- `department`
- `skill_id`
- `stage_id`
- `agent_id`
- `display_name`
- `model`
- `status`
- `usage`
- `token_delta`
- `output_preview`
- `artifact_refs`
- `error`

## API 契约

启动异步执行：

```text
POST /api/dispatch
```

请求核心字段：

```json
{
  "department": "game",
  "skill_id": "game-code-implementation",
  "objective": "实现一个最小可玩的小游戏",
  "execute": true,
  "async": true,
  "company_root": "production/companies/game-company"
}
```

响应核心字段：

```json
{
  "run_id": "run_abc",
  "job_id": "job_abc",
  "status": "queued",
  "events_url": "/runs/run_abc/events",
  "snapshot_url": "/runs/run_abc/events/snapshot"
}
```

实时事件流：

```text
GET /api/runs/<run_id>/events
```

事件快照：

```text
GET /api/runs/<run_id>/events/snapshot
```

snapshot 用于刷新页面、SSE 不可用、或者恢复 UI 状态。

## 前端实现

关键文件：

```text
frontend/src/components/ui/AgentWorkgroupPanel.tsx
frontend/src/hooks/useLiveRunEvents.ts
frontend/src/api/liveRuns.ts
frontend/src/api/client.ts
```

前端职责：

- 启动 live run。
- 建立 SSE 连接。
- 在连接失败时退回 snapshot 轮询。
- 聚合 agent 状态和 token 总量。
- 展示工具动作、输出摘要、错误信息和运行状态。

前端不负责：

- 推断 workflow 执行状态。
- 估算 token。
- 直接执行工具。
- 读取或写入后端产出文件。

## 代码工具事件

当 agent 需要写代码、改文件、运行测试或 review 时，模型输出结构化 action，由后端工具执行器处理。

事件展示重点：

- 工具名称。
- action 状态。
- 命令或路径摘要。
- changed file count。
- duration。
- output preview。
- error summary。

完整证据仍以文件或 transcript 为准，小窗只展示可读摘要。

## 安全边界

工作群小窗只是观察层。安全边界在后端：

- workspace 根路径检查。
- 敏感路径拒绝。
- 命令 allowlist。
- timeout。
- 输出截断。
- 每次工具动作写事件。

不要为了前端展示方便绕过 `code_tool_executor.py`。

## 当前限制

- SSE 是单向事件流，不处理双向控制。
- 正在运行的 job 不支持跨 API 进程恢复。
- token usage 依赖 provider 返回；provider 不返回时显示 unknown 或空值。
- 长输出只展示 preview。
- 当前主要用于单 run 观察，后续可扩展 run 列表和历史筛选。

## 后续方向

- 将 job registry 持久化。
- 增加 run timeline 和 artifact lineage。
- 对 code review 结果做专门 UI。
- 支持按 agent、tool、severity、artifact 类型筛选。
- 将 live events 与公司总管的决策请求打通。
