# OpenTower 前后端对接计划

## 1. 文档目的

本文件用于规划 `D:\Code\opentower\backend` 后端与 `D:\Code\opentower\frontend` 前端之间的第一阶段衔接工作。

目标不是把前端做成传统管理后台，而是把前端建设成一个真正可操作、可观测、可演进的 **可视化控制台**：

- 前端继续保留 3D 塔楼的沉浸式表达
- 后端继续作为唯一真实控制面
- 前端只负责把后端的运行状态、控制能力、组织结构映射成可视化交互

## 2. 当前现状

### 2.1 后端现状

后端当前已经具备可直接对接的 HTTP control plane，入口为：

- `runtime/opentower_cli/api_server.py`

现有核心接口包括：

- `GET /health`
- `POST /dispatch`
- `GET /runs/<run_id>`
- `GET /artifacts`
- `GET /incidents`
- `GET /performance`
- `GET /budget`
- `GET /references`
- `GET /governance`
- 以及 replay / resume / rollout / reorg / governance 等扩展控制面接口

后端已经具备：

- `serve-api` 启动入口
- instance-scoped 与 repo-global 两种上下文能力
- 运行检查、工件、事件、预算、性能等信息查询能力

但从“前端控制台”视角看，还缺少两个很重要的只读聚合层：

- 控制台 bootstrap 数据接口
- 最近活动 / 最近 runs 摘要接口

### 2.2 前端现状

前端当前是 Vite + React + Three 的纯展示型项目，核心文件包括：

- `src/App.tsx`
- `src/components/Scene.tsx`
- `src/components/ui/HUD.tsx`
- `src/hooks/useElevator.ts`
- `src/data/floors.json`

当前前端特点：

- 已有完整 3D 塔楼表达
- 楼层、电梯、HUD、房间、角色、粒子、霓虹等视觉效果成熟
- 没有 API 请求层
- 没有业务状态层
- 没有后端类型映射层
- 没有联调配置
- HUD 中主要指标仍是模拟值，不是后端真实状态

### 2.3 关键判断

前后端并不是“补一个 fetch 就能对接”的关系，而是要完成一次 **语义对齐**：

- 前端的楼层、面板、视觉特效，需要和后端的 `department`、`skill_id`、`phase`、`run status`、`artifact`、`incident` 建立稳定映射
- 前端不能直接消费后端原始 JSON
- 前端不能长期靠硬编码 `company_root`、部门列表、skill 列表工作

## 3. 对接目标

第一阶段建设目标：

1. 前端成为可用的可视化控制台，而不是纯展示 Demo
2. 后端继续作为唯一真实数据源和唯一控制入口
3. 建立稳定的 FE/BE 契约层，而不是在组件里散落请求逻辑
4. 先跑通“发起任务 -> 查看运行 -> 观察状态”的主闭环
5. 后续再逐步扩展 artifacts / incidents / performance / governance 等面板

第一阶段明确不做：

- 不做完整公司生成与实例化可视化流程
- 不做全量治理后台
- 不做重型权限体系
- 不做 WebSocket / SSE
- 不做所有接口的一次性接入

## 4. 设计原则

### 4.1 前端是可视化控制台，不是后台表单页

控制台的核心不是表格，而是：

- 状态感知
- 控制操作
- 运行观察
- 空间化导航
- 视觉编码

也就是说：

- 塔楼不是装饰背景
- 楼层不是纯导航锚点
- HUD 不是气氛灯牌
- 数据光束不是纯粒子特效

这些都要逐步承载真实后端状态。

### 4.2 后端仍是唯一事实来源

所有真实运行状态必须来自后端：

- run
- artifact
- incident
- performance
- budget
- references

前端不保留第二套业务真相，只保留：

- UI 状态
- 交互状态
- 轮询状态
- 缓存状态
- adapter 产出的视图模型

### 4.3 组件不直接读原始 payload

前端必须强制分层：

1. API client 层
2. adapter 层
3. 控制台状态层
4. 展示层

约束：

- Scene、HUD、Room、Building 等组件不得直接 `fetch`
- 3D 组件不得直接依赖后端原始字段命名
- 所有后端结构都先经过 adapter 再进入视图

### 4.4 先跑通最小可用垂直链路

第一期只建立一个最关键的垂直闭环：

- 连接后端
- 选中部门/楼层
- 发起 dispatch
- 获取 run_id
- 轮询 run
- 展示状态

先做深，后做广。

## 5. 第一阶段范围定义

### 5.1 首批直接接入的接口

第一阶段直接接入：

- `GET /health`
- `POST /dispatch`
- `GET /runs/<run_id>`
- `GET /artifacts`
- `GET /incidents`
- `GET /performance`
- `GET /budget`

### 5.2 第一阶段建议新增的后端只读接口

建议新增：

- `GET /console/bootstrap`
- `GET /runs` 或 `GET /activity/recent`

新增原因：

#### `GET /console/bootstrap`

作用：

- 给前端提供单一初始化入口
- 返回默认上下文
- 返回部门与 skill 目录
- 返回 UI 级配置

如果没有这个接口，前端必须硬编码：

- `company_root`
- 部门列表
- 默认 skill
- building metadata
- family 与楼层映射

这会让前端和后端配置持续漂移。

#### `GET /runs` 或 `GET /activity/recent`

作用：

- 支撑活动流
- 支撑最近运行面板
- 支撑楼层热度可视化

如果没有摘要接口，前端只能围绕“当前新建的单个 run”工作，无法像控制台一样显示系统的近期活动态势。

## 6. 推荐 FE/BE 契约

### 6.1 `GET /console/bootstrap` 推荐返回

```json
{
  "status": "ok",
  "repo_root": "D:/Code/opentower/backend",
  "mode": "instance",
  "default_company_root": "D:/Code/opentower/backend/production/companies/demo",
  "company": {
    "name": "OpenTower Demo",
    "family": "interactive_product_studio",
    "org_version_id": "orgv_123"
  },
  "ui": {
    "building_name": "NEXUS TOWER",
    "subtitle": "VISUAL CONTROL CONSOLE",
    "total_floors": 50
  },
  "departments": [
    {
      "department": "game",
      "label": "GAME",
      "floor_range": [30, 34],
      "default_skill_id": "game-core-loop-spec"
    }
  ],
  "skills": [
    {
      "department": "game",
      "skill_id": "game-core-loop-spec",
      "phase": "design",
      "stage_id": "design",
      "loop_id": "game:design"
    }
  ],
  "capabilities": {
    "budget": true,
    "artifacts": true,
    "incidents": true,
    "performance": true,
    "governance": false,
    "reorg": false
  }
}
```

### 6.2 `GET /runs` 或 recent activity 推荐返回

```json
{
  "entries": [
    {
      "run_id": "run_123",
      "department": "game",
      "skill_id": "game-core-loop-spec",
      "phase": "design",
      "review_status": "pending_review",
      "company_root": "D:/Code/opentower/backend/production/companies/demo",
      "created_at": "2026-04-23T12:00:00Z",
      "updated_at": "2026-04-23T12:02:00Z",
      "artifact_count": 3,
      "incident_count": 0
    }
  ]
}
```

### 6.3 现有 `POST /dispatch` 已可使用的字段

前端第一阶段可直接依赖：

- `run_id`
- `department`
- `skill_id`
- `phase`
- `selected_family`
- `loop_id`
- `stage_id`
- `cycle_id`
- `agents`
- `handoff_chain`
- `escalation_path`
- `acceptance_checks`
- `log_file`
- `company_root`
- `execution`

### 6.4 现有 `GET /runs/<run_id>` 可直接使用的结构

前端第一阶段可重点消费：

- `run_id`
- `run_record`
- `objective_context`
- `approval_records`
- `artifact_records`
- `checkpoints`
- `incidents`

## 7. 前端控制台信息架构

### 7.1 空间结构

前端控制台分为四类区域：

1. 3D 塔楼主视图
2. HUD 顶层运行摘要
3. 命令面板
4. 运行检查器 / 活动流 / 楼层详情面板

### 7.2 视觉语义映射

建议约定如下：

- 塔楼：组织总体运行态
- 楼层：部门或部门簇
- 电梯：当前上下文切换器
- HUD：控制台运行摘要
- 房间：部门活跃度与工作单元密度
- 角色：活动执行单元氛围表达
- 光束：跨部门流转 / handoff / 数据活动
- 颜色状态：run / incident / review 状态

### 7.3 楼层与后端的映射

当前 `floors.json` 需要扩展为“视觉楼层配置 + 业务语义映射”。

建议每个楼层段至少增加：

- `departmentId`
- `departmentLabel`
- `defaultSkillId`
- `family`
- `isInteractive`
- `statusPalette`
- `supportedPanels`

示例：

```json
{
  "range": [30, 34],
  "name": "ENGINEERING_OPS",
  "short": "ENG_OPS",
  "description": "Engineering operations center",
  "departmentId": "game",
  "departmentLabel": "GAME",
  "defaultSkillId": "game-core-loop-spec",
  "isInteractive": true
}
```

## 8. HUD 重构计划

当前 HUD 中的指标是模拟值，需要替换为真实控制台摘要。

### 8.1 第一阶段必须真实化的指标

- backend connection
- current company / company root
- selected department
- active run id
- run phase
- review status
- artifact count
- incident count

### 8.2 可保留视觉模拟但需降级表达的部分

- 粒子脉冲
- 动效节奏
- 某些环境感指标

### 8.3 建议 HUD 主指标

建议把现有四个指标改为：

- `RUN`
- `PHASE`
- `ARTIFACTS`
- `INCIDENTS`

之后可增补：

- `CHECKPOINTS`
- `REVIEWS`
- `PERF`
- `BUDGET`

## 9. 前端状态架构

### 9.1 状态分层

前端建议建立统一控制台状态层，至少包含：

- `connection`
- `bootstrap`
- `selectedFloor`
- `selectedDepartment`
- `dispatchDraft`
- `activeRunId`
- `runDetailsById`
- `recentRuns`
- `panelState`
- `pollingState`
- `errors`

### 9.2 技术选择

第一阶段建议：

- React Context + `useReducer`
- 自定义 hooks
- 原生 `fetch`

不建议第一阶段就引入：

- Zustand
- Redux
- React Query

原因：

- 当前前端仍然偏展示项目
- 先把边界和语义跑通更重要
- 额外状态库会提高迁移复杂度

## 10. 前端 API 分层设计

### 10.1 目录建议

前端新增：

- `src/api/types.ts`
- `src/api/http.ts`
- `src/api/opentowerClient.ts`
- `src/api/adapters/bootstrap.ts`
- `src/api/adapters/run.ts`
- `src/api/adapters/activity.ts`
- `src/state/console-context.tsx`
- `src/hooks/useBackendHealth.ts`
- `src/hooks/useConsoleBootstrap.ts`
- `src/hooks/useRunPolling.ts`
- `src/hooks/useRecentRuns.ts`
- `src/components/ui/CommandDeck.tsx`
- `src/components/ui/RunInspector.tsx`
- `src/components/ui/ActivityFeed.tsx`
- `src/components/ui/FloorDetailPanel.tsx`
- `src/components/ui/ConnectionBadge.tsx`

### 10.2 API 层职责

#### `http.ts`

负责：

- base URL
- JSON 请求封装
- timeout
- abort
- 错误统一化

#### `opentowerClient.ts`

负责：

- `getHealth()`
- `getBootstrap()`
- `dispatchRun()`
- `getRun()`
- `getRecentRuns()`
- `getArtifacts()`
- `getIncidents()`
- `getPerformance()`
- `getBudget()`

#### adapter 层

负责把后端 payload 转成前端 UI 模型，例如：

- `RunSummaryViewModel`
- `RunInspectorViewModel`
- `FloorStatusViewModel`
- `HudMetricsViewModel`

## 11. 前端页面与交互规划

### 11.1 启动流程

1. 前端加载
2. 请求 `/health`
3. 请求 `/console/bootstrap`
4. 初始化默认楼层与部门上下文
5. 拉取 recent runs
6. 启动控制台轮询

### 11.2 命令面板流程

新增 `CommandDeck`，用于：

- 显示当前选中部门
- 显示可选 skill
- 输入 objective
- 选择是否 execute
- 发起 dispatch

最小字段：

- `department`
- `skill_id`
- `objective`
- `execute`

### 11.3 运行检查器流程

新增 `RunInspector`，用于显示：

- 基础 run 摘要
- objective context
- approval records
- artifact records
- checkpoints
- incidents

### 11.4 活动流流程

新增 `ActivityFeed`，用于显示：

- 最近 runs
- 当前活动 run
- 部门热度
- 点击活动项后切换视角和 inspector

## 12. 轮询与刷新策略

第一阶段统一用轮询，不引入实时推送。

### 12.1 轮询频率

- `/health`：30 秒
- active run：2 到 3 秒
- recent runs：5 到 10 秒
- `artifacts/incidents/performance/budget`：按面板打开时请求

### 12.2 轮询停止条件

- run 达到终态
- 页面切后台
- 用户切换 active run
- 组件卸载

### 12.3 轮询实现要求

- 必须支持 `AbortController`
- 不能叠加并发轮询
- 断线后必须可恢复
- 轮询逻辑只放在 hooks / state 层

## 13. 视觉联动策略

### 13.1 楼层状态

每个楼层至少支持以下状态：

- `idle`
- `active`
- `running`
- `awaiting_review`
- `blocked`
- `completed`

建议视觉编码：

- `idle`：低亮度常态
- `running`：高亮脉冲
- `awaiting_review`：黄色闪烁
- `blocked`：红色告警
- `completed`：稳定青色

### 13.2 房间和屏幕状态

房间中的屏幕光效可以和以下信息联动：

- 当前楼层活跃 run 数
- 当前楼层 phase
- 当前楼层 incident 数

### 13.3 数据光束状态

数据光束可以和以下信息联动：

- 活跃 run 数量
- handoff_chain 长度
- 当前部门热度

## 14. 公司上下文策略

第一阶段建议采用 **单活动公司上下文**。

规则：

- 启动时由 bootstrap 返回 `default_company_root`
- 前端统一在 context 中保存该值
- 所有 instance-scoped 请求自动注入 `company_root`

这样能避免：

- 每个组件自己拼 query
- 不同面板使用不同 company_root
- 前后端上下文漂移

第二阶段再考虑多实例切换：

- 顶部 company selector
- 切换实例时刷新 bootstrap / recent runs / floor heatmap

## 15. 开发环境衔接

### 15.1 后端启动方式

```bash
python -m opentower_cli serve-api --host 127.0.0.1 --port 8765
```

### 15.2 前端开发代理

建议在 `vite.config.ts` 中增加 proxy：

- `/api` -> `http://127.0.0.1:8765`

前端统一通过：

- `VITE_API_BASE_URL=/api`

这样可以：

- 避免开发期 CORS 问题
- 保持前端环境切换简单
- 为后续反向代理部署保留空间

## 16. 实施里程碑

### M0. 契约冻结

输出：

- 控制台一期范围确认
- 楼层与部门映射确认
- bootstrap 与 recent-runs 契约确认
- HUD 真值指标确认

验收：

- 有明确接口草案
- 有楼层映射方案
- 有组件职责边界

### M1. 后端补齐控制台只读层

工作：

- 新增 `GET /console/bootstrap`
- 新增 recent-runs 摘要接口
- 更新文档
- 增加测试

验收：

- 前端不需要硬编码后端上下文目录
- recent-runs 能驱动活动流

### M2. 前端基础设施

工作：

- 建 API 层
- 建 adapter 层
- 建 console state 层
- 配置 Vite proxy
- 建 `.env.example`

验收：

- 前端组件不直接 `fetch`
- 所有接口都有统一 client

### M3. 跑通 dispatch 主链路

工作：

- 新建 `CommandDeck`
- 调用 `/dispatch`
- 保存 `run_id`
- 轮询 `/runs/<run_id>`
- HUD 与活动流显示真实状态

验收：

- 能从前端发起一次真实 run
- 能在 UI 中查看该 run 的主要状态

### M4. 跑通 run 观察链路

工作：

- 新建 `RunInspector`
- 接入 artifacts / incidents / checkpoints
- 支持从活动流切换 run

验收：

- 单次 run 的检查信息可在 UI 内完整查看

### M5. 视觉联动

工作：

- 楼层状态着色
- 光束动态联动
- HUD 指标替换
- 选层与部门上下文联动

验收：

- 3D 场景能表达真实后端状态，而不是纯装饰

### M6. 第二阶段扩展

工作：

- 接 `performance`
- 接 `budget`
- 接 `references`
- 评估 `governance` / `reorg` 是否进入可视化控制台

验收：

- 控制台从“单 run 观察”升级到“整体运行态势观察”

## 17. 文件级修改建议

### 17.1 后端计划修改文件

- `runtime/opentower_cli/api_server.py`
- `docs/platform/lifecycle-control.md`
- `tests/test_cli_runtime.py`

必要时补充：

- `runtime/opentower_cli/runtime_service.py`
- `runtime/opentower_cli/config_loader.py`

### 17.2 前端计划修改文件

修改：

- `src/App.tsx`
- `src/components/Scene.tsx`
- `src/components/ui/HUD.tsx`
- `src/hooks/useElevator.ts`
- `src/data/floors.json`
- `src/utils/floorConfig.ts`
- `vite.config.ts`

新增：

- `src/api/*`
- `src/state/*`
- `src/hooks/useBackendHealth.ts`
- `src/hooks/useConsoleBootstrap.ts`
- `src/hooks/useRunPolling.ts`
- `src/hooks/useRecentRuns.ts`
- `src/components/ui/CommandDeck.tsx`
- `src/components/ui/RunInspector.tsx`
- `src/components/ui/ActivityFeed.tsx`
- `src/components/ui/FloorDetailPanel.tsx`
- `src/components/ui/ConnectionBadge.tsx`

## 18. 测试与验证

### 18.1 后端测试

新增覆盖：

- bootstrap 路由
- recent-runs 路由
- 错误返回结构
- company_root 注入逻辑

### 18.2 前端测试

重点测：

- adapter 层
- reducer / state 层
- 命令面板交互
- 轮询逻辑
- 错误状态降级

不要求第一阶段重点测试：

- Three 场景细节渲染
- 氛围特效动画

### 18.3 联调验收清单

必须验证：

1. 后端关闭时前端能进入 disconnected 模式
2. health 成功
3. bootstrap 成功
4. dispatch 成功
5. run 轮询成功
6. 选中楼层与部门切换正确
7. recent-runs 能驱动活动流
8. artifacts / incidents 面板可用
9. `company_root` 在 instance-scoped 请求中被稳定注入
10. HUD 显示真实 run 状态

## 19. 主要风险与规避策略

### 风险 1：前端长期硬编码业务目录

表现：

- 前端写死 `company_root`
- 写死部门与 skill 映射

规避：

- 必须尽快补 bootstrap 接口

### 风险 2：前端直接消费后端原始 JSON

表现：

- 后端字段名一变，前端大面积崩

规避：

- 统一 adapter 层

### 风险 3：HUD 继续保留假指标

表现：

- 控制台看起来很炫，但不可信

规避：

- 第一阶段就替换关键 HUD 指标

### 风险 4：3D 展示层和业务状态层耦合

表现：

- 组件内到处是请求逻辑
- 场景组件难维护

规避：

- 状态层和展示层强制分离

### 风险 5：后端缺少轻量摘要接口导致前端高频拉大对象

表现：

- 首屏慢
- 轮询重
- 文件态后端压力增大

规避：

- recent-runs 必须返回摘要，不返回完整 inspect payload

## 20. 最终建议

本次对接应坚持以下路线：

1. 先把前端做成真正的可视化控制台
2. 先做最关键的 dispatch/run 闭环
3. 先补 bootstrap 和 recent-runs 两个只读聚合层
4. 坚持 adapter + state + presentation 分层
5. 让 3D 视觉表达真实后端状态，而不是继续停留在纯模拟层

第一阶段的成功标准不是“所有接口都接了”，而是：

- 前端已经成为真实控制台
- 用户能通过 UI 发起任务并观察运行状态
- 塔楼场景能够表达真实后端活动
- 后续扩展不会推翻现有结构


