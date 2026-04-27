# OpenTower 收口摘要

日期：2026-04-28

## 当前状态

OpenTower 是一个多智能体公司平台单仓库：后端提供 Python 仓库，前端提供 Vite/React/Three 可视化控制台。

当前已具备游戏、影视、金融三大公司，公司实例拥有自己的总管、agents、skills、tools、运行事件和产出目录。

我们希望做到的是，一键生成并管理你的Agent公司。

当前仓库结构：

```text
opentower/
├── backend
├── frontend
├── docs
└── scripts
```

后端是唯一控制平面，前端是可视化控制台。模型配置统一读取根 `auth.json`，真实公司实例位于 `backend/production/companies/<company-id>`。

## 已完成能力

- 统一 monorepo 结构，保留 `backend/` 和 `frontend/` 各自运行边界。
- 增加公司总管小窗，支持按公司实例对话和上下文保留。
- 增加 Agent 工作群小窗，展示异步 workflow 的实时事件、agent turn、tool action、token 和产出摘要。
- 增加产出小窗，支持按公司实例查看输出并打开后端确认过的产出目录。
- 增加产出摘要接口和前端未读状态：最小化时显示 `NEW`，公司切换项显示未读小点。
- 增加预算设置/重置小窗，支持修改上限、清零用量、恢复默认值，并同步刷新 overview。
- 优化 Agent 小人交互：真实 agent 高亮，点击后显示状态卡，不再 hover 自动弹窗。
- 统一前端 API client 到 `frontend/src/api/client.ts`。
- 统一后端 LLM 调用入口到 `backend/runtime/opentower_cli/llm_gateway.py`。
- 统一模型配置到根 `auth.json`，HTTP API 不接受 provider/model/key 覆盖。
- 自然语言分发只走 LLM 总管理解，不再回退到关键词规则 workflow 路由；歧义产出由 `ask_user` 追问用户选择。
- 增加模型状态和测试接口：`GET /api/model/status`、`POST /api/model/test`。
- 区分 repo-global `OpenTower Reference Group` 和真实公司实例，前端选择器使用 `instances_only=1`。
- 增加受控代码工具链路和 code review 协议。

## 文档更新

- `README.md`：更新 monorepo、模型配置、API 契约和验证命令。
- `backend/README.md`：更新后端架构、LLM gateway、operator、live runs、outputs 和开发约束。
- `backend/README_CN.md`：重写为 UTF-8 中文说明。
- `backend/docs/platform/provider-configuration.md`：更新根 `auth.json`、DeepSeek alias、无 fallback 策略和 gateway 规则。
- `docs/frontend-backend-integration.md`：重写为当前前后端集成说明。
- `docs/live-agent-workgroup-plan.md`：重写为实时工作群实现说明。
- `docs/agent-code-execution-loop-summary.md`：重写为中文代码执行链路说明。
- `docs/frontend-page-optimization-recommendations.md`：标注 P0/P1 已落地，保留 P2 收敛方向。
- `.opentower-internal/opentower-current-architecture-dev-note-cn.md`：新增详细内部开发说明，已被 `.gitignore` 忽略。

## 当前验证记录

近期已完成：

- 前端：`npm run build` 通过，仅保留 Vite large chunk warning。
- 后端 targeted tests：产出摘要与预算接口相关测试通过。
- 后端 full tests：`330 passed in 168.02s`。
- 后端 LLM 状态：`/model/status` 返回 `execute_ready=true`。
- operator chat smoke：返回 provider `openai-compatible`，`fallback_reason=null`。
- 文档收口：`git diff --check` 通过。
- 内部说明：`git check-ignore` 确认 `.opentower-internal/` 生效。

## 已知非阻塞问题

- Vite large chunk warning：需要后续做代码分割，不影响当前构建正确性。
- 异步 job registry 当前是进程内实现，不是可恢复分布式队列。
- 旧运行 residue 仍需人工判断哪些是实例快照、哪些是本地状态。
- 外部编码工具 adapter 尚未落地；如果后续接入，必须接在工具边界后面，不应绕过 `code_tool_executor.py`。

## 后续方向

- 给前端增加模型状态小窗或状态灯。
- 强化产出窗口的筛选、预览和 artifact lineage。
- 将 live run job registry 升级为可恢复队列。
- 完善公司生成后的自动体检：operator、skills、tools、memory、outputs、model、workflow 全链路验证。
- 持续清理旧文档和历史计划，保留当前架构说明作为主入口。
