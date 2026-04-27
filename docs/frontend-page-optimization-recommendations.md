# OpenTower 前端页面优化记录与后续建议

日期：2026-04-28

## 当前状态

P0/P1 已落地：

- 产出文件按钮已改为“查看工作群”，点击只打开对应 run 的工作群，不触发页面回退。
- 预算设置/清零/恢复默认已接入后端 API，并在成功后刷新全局 overview。
- 产出 `NEW`、公司未读小点和本地已读标记已通过 `/outputs/summary` 接入。
- Agent 小人已改为真实 agent 高亮，点击后显示状态卡，不再 hover 自动弹窗。

P2 仍作为后续整理方向，重点是抽公共 hooks 和进一步收敛小窗视觉系统。

## 目标

前端当前已经具备公司总管、工作群、产出、预算等小窗。这份文档记录已完成的 P0/P1 交互修复，并保留 P2 级别的后续收敛建议。

## 总体原则

- 后端仍然是状态源，前端只缓存 UI 阅读状态和临时交互状态。
- 小窗风格保持统一，不新增割裂的后台管理页。
- 所有“已读/未读/新产出”属于前端 UI 状态，可以存 `localStorage`，但产出列表和预算数据必须来自后端。
- 所有按钮必须有明确结果：切换小窗、打开目录、刷新数据、打开工作群，不允许点击后页面回退或没有反馈。

## P0：交互正确性（已落地）

### 1. 产出文件的“运行”按钮

现象：

- 点击产出文件中的“运行”后，页面可能切回/倒退到其他视图。
- 有时没有真正打开对应 run 的工作群。

已实现：

- 将按钮文案从“运行”改为“查看运行”或“打开工作群”，避免误解为重新执行。
- `OutputsPanel` 内部点击 run 按钮时显式 `event.stopPropagation()`，避免被外层选择/关闭逻辑影响。
- `onOpenRun(runId)` 后应只切换右侧小窗到 `workgroup`，不触发楼层导航和产出窗口状态重置。
- 如果该 run 没有 live events，工作群应显示“该 run 只有历史产出/无实时事件”，而不是空白。

验收：

- 点击任意产出文件的运行按钮，右侧切到工作群并显示对应 `run_id`。
- 不改变楼层、不关闭整个 HUD、不触发浏览器历史后退。

### 2. 预算设置后数据刷新

现象：

- 清零或修改上限后，小窗数据未稳定刷新。

已实现：

- `POST /budget/update` 和 `POST /budget/reset` 返回后，直接使用响应里的 `company_entries` 覆盖本地 state。
- 同时触发一次全局 overview refresh，让 Dock 上的预算百分比同步更新。
- mutation 期间锁定按钮，完成后显示明确 notice。

验收：

- 修改 token 上限后，小窗中的上限和 Dock 文案立即变化。
- 清零后 `current_usage` 立即显示为 0。

### 3. 预算界面重叠

现象：

- 预算小窗在窄屏或资源名较长时可能重叠。

已实现：

- 限制 `.budget-row` 三列最小宽度，窄屏下切为单列。
- 所有长文本使用 `min-width: 0`、`overflow: hidden`、`text-overflow: ellipsis`。
- action 区域在小宽度下从三列变两列/一列。

验收：

- 右侧抽屉宽度 `326px` 时，预算项、数字、按钮不重叠。

## P1：通知与已读模型（已落地）

### 4. 产出小窗 NEW 状态

需求：

- 产出小窗最小化时，只要任意真实公司有新产出，Dock 按钮显示 `NEW`。
- 切换公司时，有新产出的公司名后面显示小点。
- 用户看过该公司产出后，小点消失。

已实现架构：

- 后端提供轻量接口：`GET /outputs/summary`。
- 返回每个公司：`company_id`、`company_root`、`latest_output_modified_at_utc`、`total_count`。
- 前端保存 `localStorage["opentower.outputs.read.<companyKey>"] = latestSeenModifiedAt`。
- Dock `NEW` 判断：存在任一公司 `latest_output_modified_at_utc > localReadTimestamp`。
- 公司小点判断：该公司存在未读产出。
- 用户打开产出小窗并切到该公司后，写入该公司的 read timestamp。

验收：

- 后端新增产出后，不打开产出小窗时 Dock 显示 `NEW`。
- 打开有新产出的公司后，该公司的小点消失。
- 其他公司未读状态不被误清除。

## P1：Agent 小人交互（已落地）

### 5. 已存在智能体高亮

现象：

- 当前小人视觉状态不够区分“真实存在/有活动/空状态”。

已实现：

- 真实 agent 使用更高亮材质或轮廓描边。
- idle agent 使用低饱和但仍可见状态。
- active/recent/blocked 三类状态用稳定颜色，而不是只靠 hover tooltip。

验收：

- 不移动鼠标也能看出哪些楼层/位置有真实 agent。

### 6. 点击而非 hover 显示状态

需求：

- 鼠标移动不弹状态，点击智能体后才显示详情。

已实现：

- `Character` 组件把 hover tooltip 改为 click selection。
- HUD 维护 `selectedAgentId`，点击空白或关闭按钮清除。
- Agent 详情卡展示：agent id、部门、状态、最近 run、token、review、工具权限摘要。

验收：

- hover 只做轻微高亮，不弹大信息。
- click 后详情稳定停留，便于阅读。

## P2：数据与刷新一致性（后续）

### 7. 统一小窗刷新协议

当前多个小窗各自请求公司列表和状态，容易出现刷新不同步。

建议：

- 抽出 `useCompanySelector()`，统一公司列表、当前公司、真实实例过滤。
- 抽出 `usePanelRefresh()`，统一 loading、notice、error 和 reload nonce。
- 所有 mutation 成功后支持通知上层 `onDataChanged()`，由 `HUD` 决定是否刷新 overview。

验收：

- operator、outputs、budget 切换公司行为一致。
- 更新预算、打开产出、下发任务后，对应小窗和 Dock 状态同步。

## P2：视觉一致性（后续）

### 8. 小窗视觉系统收敛

建议：

- 把小窗通用结构抽成：header、hero、toolbar、status grid、list row、notice/error。
- 保持当前“霓虹控制台”风格，但减少重复 CSS。
- 中文模式下统一取消过强 uppercase/letter spacing。

验收：

- 预算、产出、总管、工作群的小窗密度、按钮高度、错误提示一致。

## 执行记录

1. 已修复产出“查看工作群”按钮语义和点击行为。
2. 已完成预算小窗刷新与重叠修复。
3. 已增加 `/outputs/summary` 和产出 NEW/小点/已读机制。
4. 已改 agent 小人为点击选中模型。
5. 后续抽公共 hooks，减少小窗重复请求和重复状态。
6. 后续做 CSS 收敛，统一窄屏表现。

## 不建议现在做

- 不建议把预算、产出、agent 状态全部塞进一个大后台页；会破坏当前小窗控制台体验。
- 不建议前端直接写文件或直接访问本地路径；仍应全部走后端 API。
- 不建议把未读状态写进后端治理数据；这是 UI 阅读状态，本地保存即可。
