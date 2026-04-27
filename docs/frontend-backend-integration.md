# OpenTower 前后端集成说明

## 目标

本文记录当前前端与后端的集成边界。OpenTower 前端不是独立业务后台，而是后端控制平面的可视化操作台。

核心原则：

- 后端是唯一事实来源。
- 前端负责展示、交互和状态编排。
- 前端不接触模型密钥。
- 前端不直接执行代码工具。
- 前端不保存第二套业务状态。

## 当前架构

```text
frontend/ Vite + React + Three
    │
    │ /api 代理
    ▼
backend/runtime/opentower_cli/api_server.py
    │
    ├── company/operator/workflow/runtime APIs
    ├── llm_gateway.py
    ├── workflow_executor.py
    ├── code_tool_executor.py
    ├── live_events.py
    └── production/companies/<company-id>
```

前端默认通过 Vite proxy 访问 `/api`。后端真实接口路径不带 `/api`。

## 前端 API 约束

所有 JSON API 请求走：

```text
frontend/src/api/client.ts
```

现有 API 模块：

- `frontend/src/api/operator.ts`
- `frontend/src/api/liveRuns.ts`
- `frontend/src/api/outputs.ts`

组件层不要直接 `fetch`。新增接口时先放到 `frontend/src/api/`，再由组件消费。

`client.ts` 负责：

- 统一 API base。
- 统一 query/body 组装。
- 统一 company locator。
- 统一错误消息。
- 避免每个组件散落 `/api` 拼接逻辑。

## 公司选择

真实公司选择器应调用：

```text
GET /api/companies?instances_only=1
```

`OpenTower Reference Group` 是 repo-global 参考层，不是真实公司实例，不应出现在普通公司总管/产出/工作群选择器中。

## 总管小窗

前端文件：

```text
frontend/src/components/ui/CompanyOperatorPanel.tsx
```

后端接口：

```text
GET  /api/operator
POST /api/operator/chat
```

能力：

- 按公司实例切换。
- 与公司总管自然语言对话。
- Enter 发送，Shift+Enter 换行。
- 按公司保留对话上下文。
- 总管可返回待确认的 dispatch 请求。
- 用户确认后再触发真实执行。

设计边界：

- 自然语言理解由后端 operator + LLM gateway 处理。
- 前端不做规则路由。
- 后端自然语言路径也不做关键词 workflow 兜底；LLM 不可用时显示模型/配置错误。
- 产出形态不明确时，总管通过 `ask_user` 追问，并给出 HTML 游戏、Python 游戏、Markdown 文档、JSON 规格、代码 patch 等具体选项。
- 前端只展示 pending action 和确认入口。

## Agent 工作群小窗

前端文件：

```text
frontend/src/components/ui/AgentWorkgroupPanel.tsx
frontend/src/hooks/useLiveRunEvents.ts
frontend/src/api/liveRuns.ts
```

后端接口：

```text
POST /api/dispatch
GET  /api/runs/<run_id>/events
GET  /api/runs/<run_id>/events/snapshot
```

执行方式：

```json
{
  "execute": true,
  "async": true
}
```

工作群展示：

- run 状态。
- agent turn 开始/完成。
- tool action 开始/完成/失败。
- token usage。
- output preview。
- artifact refs。

传输策略：

- 优先使用 SSE 事件流。
- 不可用时使用 snapshot 轮询。
- 长输出只展示 preview，完整内容走产出文件。

## 产出小窗

前端文件：

```text
frontend/src/components/ui/OutputsPanel.tsx
frontend/src/api/outputs.ts
```

后端接口：

```text
GET  /api/outputs
GET  /api/outputs/summary
POST /api/outputs/open-folder
```

能力：

- 按公司实例切换。
- 列出 final output、tool evidence、artifact 等文件。
- 展示大小、更新时间、run id。
- 最小化时通过 summary + 本地已读标记显示 `NEW`，切换公司时显示未读小点。
- 一键打开后端解析出的产出目录。

安全边界：

- 前端不传任意本地路径。
- 后端只打开当前公司实例允许的输出目录。

## 预算小窗

前端文件：

```text
frontend/src/components/ui/BudgetPanel.tsx
frontend/src/api/budget.ts
```

后端接口：

```text
GET  /api/budget
POST /api/budget/update
POST /api/budget/reset
```

能力：

- 按公司实例切换。
- 查看公司级预算项的已用量、上限、默认值和状态。
- 修改单个预算项上限。
- 清零单个预算项用量。
- 清零用量并恢复该预算项默认上限。

设计边界：

- 前端不直接写 `budgets.json`。
- 后端只允许更新公司级预算资源，不接受任意文件路径或任意 budget id。

## 模型状态

后端接口：

```text
GET  /api/model/status
POST /api/model/test
```

用途：

- 检查当前 `auth.json` active provider。
- 检查模型、base URL、key 是否存在。
- 判断 `execute_ready`。
- 做真实轻量调用。

前端后续可以增加“模型状态”小窗或状态灯，但不应让前端直接编辑或保存密钥。

## 关键 API

```text
GET  /api/health
GET  /api/overview
GET  /api/companies?instances_only=1
GET  /api/company
GET  /api/agents
GET  /api/workflows
GET  /api/model/status
POST /api/model/test
GET  /api/operator
POST /api/operator/chat
POST /api/dispatch
GET  /api/runs/<run_id>
GET  /api/runs/<run_id>/events
GET  /api/runs/<run_id>/events/snapshot
GET  /api/outputs
GET  /api/outputs/summary
POST /api/outputs/open-folder
GET  /api/budget
POST /api/budget/update
POST /api/budget/reset
```

## 当前已知问题

- 前端 build 可能出现 Vite large chunk warning，需要后续做代码分割。
- live run job registry 目前是进程内实现，不是可恢复分布式队列。
- 旧文档曾存在编码问题，当前入口文档已开始替换。
- company selector、operator、outputs、workgroup 都应统一使用真实实例列表，避免再把 repo-global reference group 当作公司。

## 后续方向

- 增加模型状态小窗。
- 扩展预算、产出窗口的筛选和预览能力。
- 增强工作群中 code review、changed files、tool evidence 的展示。
- 将 job registry 升级为可恢复队列。
- 保持“小窗口控制台”风格，不引入割裂的重后台页面。
