# OpenTower 公司生成与 Skills/Tools 落地计划

## 1. 目标

把 OpenTower 从“已具备公司生成和 company skill 实例化能力的平台”推进到“可基于平台固定层，一键生成公司并为该公司自动搜索、生成、绑定、验证和优化 skills/tools 的平台”。

这条计划要解决的不是单独某一个 `skill` 或 `tool` 的接入问题，而是统一打通以下链路：

`discover -> local search -> online search -> generate/adapt -> bind -> instantiate -> execute -> retrieve -> register -> validate -> optimize`

## 2. 核心边界

### 2.1 平台固定层

平台固定层是 OpenTower 作为公司生成平台本身已经敲定、由开发者维护的稳定底座，包括：

- family taxonomy
- reference library 与 promotion 规则
- 角色母版与 skill 母版
- 预算、证据、artifact、checkpoint、governance 规则
- 本地/在线搜索策略框架
- tool 类型体系与默认权限模型

固定层的特点：

- 可复用
- 可版本化
- 不由某个公司实例在运行中直接改写
- 是所有公司实例动态生成能力的母版

### 2.2 公司实例动态层

公司实例动态层是根据用户 brief、family、reference、运行结果和优化建议生成的公司专属配置，包括：

- company blueprint
- company skill catalog / skill graph / review gates
- company tool catalog / tool bindings / tool readiness
- generated agent/skill/tool definitions
- org versions
- run history / memory / artifacts / budgets / checkpoints
- 后续优化与 reorg 提案

动态层的特点：

- 可以本地搜索或在线搜索
- 可以自动生成、适配和优化
- 可以随着运行结果迭代
- 必须保留 provenance 和 validation 状态

## 3. 当前基础能力与缺口

### 3.1 已有基础

- `discover_company_architecture` 已具备 family 选择与 reference 匹配能力。
- `build_company_blueprint` 已具备 company skill catalog、skill graph、review gates、generated skill definitions 的生成能力。
- `instantiate_company_from_blueprint` 已具备把 company skill catalog 和 generated skill docs 写入实例的能力。
- collaboration kernel 已具备 memory、artifact、budget、checkpoint、performance、reorg 等基础设施。
- simulation suite 与 rollout gates 已具备基础验证骨架。

### 3.2 当前缺口

- skills 的“搜索 or 生成”还没有被抽象成显式策略。
- tools 还没有 company-level 的 authoritative catalog/binding/readiness。
- 在线搜索还没有被接入 skills/tools 的正式决策流程。
- tool runner / tool broker 还没有进入执行主链。
- retrieve/register/test/optimize 还没有同时覆盖 skills 与 tools。

## 4. 总体设计

### 4.1 Skills 策略

建议为 company skills 引入显式策略枚举：

- `local_search`
- `online_search`
- `hybrid_search`
- `generate_only`
- `search_then_adapt`

默认策略：

- `search_then_adapt`

原因：

- 先复用平台固定层和 reference library 中已被验证的结构
- 匹配度不足时再生成公司专属 skill
- 避免每次都从零生成，降低漂移和治理成本

### 4.2 Tools 策略

建议为 company tools 引入与 skills 对齐的策略枚举：

- `local_search`
- `online_search`
- `hybrid_search`
- `generate_only`
- `search_then_bind`

默认策略：

- `search_then_bind`

原因：

- tools 更偏环境解析和能力绑定，不宜默认凭空生成执行后端
- 需要区分“理想需要的 tool”与“当前环境已就绪的 tool”

## 5. 权威对象设计

### 5.1 固定层对象

- `platform_skill_catalog`
- `platform_tool_catalog`
- `platform_agent_defs`
- `platform_policies`
- `platform_search_strategies`

### 5.2 动态层对象

- `company_skill_catalog`
- `company_skill_graph`
- `company_review_gates`
- `company_tool_catalog`
- `company_tool_bindings`
- `company_tool_gates`
- `company_tool_readiness`
- `company_generated_definitions`

### 5.3 通用字段

skills/tools 都建议带以下字段：

- `strategy`
- `source_type`
- `source_id`
- `provenance`
- `readiness`
- `validation_status`
- `last_validated_at`

推荐的 `source_type`：

- `platform_seed`
- `reference_match`
- `generated`
- `optimized`
- `manual_override`

## 6. 本地搜索流程

### 6.1 Skills 本地搜索

搜索源：

- 平台固定层 skill seeds
- reference library
- 当前公司历史 org version
- 同 family 的已推广 reference package

输出：

- 匹配 skill 列表
- 匹配分数
- 兼容性判断
- adaptation rationale

决策规则：

- 高匹配且 gates/loop/tool 需求兼容：直接搜索复用
- 中匹配但部分字段不兼容：搜索后适配
- 无可用匹配：进入生成

### 6.2 Tools 本地搜索

搜索源：

- 平台固定层 tool seeds
- 本地 MCP 配置
- 本机可执行项
- 本地环境变量与 credentials
- 已安装 connector / plugin

输出：

- `tool_id`
- `capabilities`
- `kind`
- `readiness`
- `missing_requirements`

## 7. 在线搜索流程

### 7.1 Skills 在线搜索

在线搜索不是直接让模型漫游互联网找 prompt，而是受控搜索：

- 远程 reference 库
- 远程 template marketplace
- 远程 company package registry
- 受控文档源

输出必须结构化：

- `matched_package_id`
- `family`
- `skill_catalog`
- `applicability_boundaries`
- `provenance`

### 7.2 Tools 在线搜索

在线搜索应优先面向可执行能力注册表，而不是普通网页：

- MCP server registry
- connector marketplace
- provider capability discovery
- remote readiness probe

输出必须结构化：

- `tool_id`
- `kind`
- `required_credentials`
- `required_runtime`
- `installation_hint`
- `binding_endpoint`

### 7.3 在线搜索降级

- 在线搜索失败时自动降级到本地搜索
- 在线搜索成功但 readiness 不满足时标记为 `degraded`
- 高风险 tool 禁止无审批自动安装

## 8. 生成与适配流程

### 8.1 Company Skills 生成

从平台固定层母版出发，结合：

- selected family
- matched references
- brief constraints
- tool requirements
- evidence contract

生成：

- `company_skill_catalog`
- `company_skill_graph`
- `company_review_gates`
- `generated skill docs`

### 8.2 Company Tools 生成

生成的不是“真正的执行程序”，而是该公司理想应拥有的 tool profile：

- `company_tool_catalog`
- `company_tool_bindings`
- `company_tool_gates`
- `company_tool_readiness` 占位

例如：

- 游戏公司默认需要 `filesystem`、`edit`、`grep`、`shell(test/build)`、`git`
- 金融公司默认需要 `market_data`、`news/search`、`spreadsheet/sql`
- 内容工作室默认需要 `browser/docs`、`asset_registry`、`editorial_review`

## 9. 实例化与绑定

`instantiate-company` 需要升级为：

1. 写入 company skill catalog
2. 写入 company tool catalog
3. 生成 company skill/tool definitions
4. 解析本地/在线可绑定工具
5. 写入 tool readiness 快照
6. 输出缺失项与降级说明

实例化结果至少包含：

- `org-versions/v1/skill-catalog.json`
- `org-versions/v1/tool-catalog.json`
- `generated/skills/...`
- `generated/tools/...`
- `runtime/tool-readiness.json`

## 10. 执行期流程

### 10.1 Retrieve

执行前需要统一检索：

- semantic/episodic memory
- matched references
- current org version
- tool readiness
- 上一轮 run artifacts

### 10.2 Register

执行中与执行后需要统一注册：

- run records
- tool resolution events
- tool outputs
- transcripts
- final outputs
- validation reports

### 10.3 Budget

执行期统一接入：

- `tokens`
- `provider_spend`
- `runtime_seconds`
- `artifact_volume`
- `external_tool_quota`
- `human_review_slots`

### 10.4 Governance

执行期统一检查：

- required evidence
- required reviews
- allowed tools
- prohibited capabilities
- provenance completeness

## 11. 测试与验证

### 11.1 Schema Validation

- blueprint 中 skills/tools 对齐校验
- tool bindings 与 skill ids 对齐校验
- readiness payload 结构校验

### 11.2 Simulation

simulation suite 扩展以下 case：

- local skill search hit
- online skill search hit
- skill miss -> generate
- local tool search hit
- tool readiness missing credentials
- online tool discovery hit
- budget exhaustion under tool execution
- evidence missing after tool run

### 11.3 Smoke Runs

首批 smoke run 建议覆盖：

- 游戏公司：从 concept -> core-loop -> pipeline
- 金融公司：从 macro-brief -> thesis -> risk-war-room
- 内容公司：从 positioning -> season-arc -> production-board

## 12. 优化闭环

### 12.1 Skills 优化

基于：

- run outcomes
- evidence completion rate
- review failures
- handoff quality
- operator feedback

产出：

- skill rewrite proposal
- review gate tightening/relaxation proposal
- stage artifact requirement proposal

### 12.2 Tools 优化

基于：

- readiness failure frequency
- missing tool incidents
- tool success rate
- budget burn
- artifact usefulness

产出：

- 新 tool binding proposal
- tool replacement proposal
- online/local strategy switch proposal

### 12.3 Promotion

验证稳定后可进入：

- promoted skill reference
- promoted tool profile
- promoted company reference package

## 13. 里程碑

### M1. 分层与 Schema

- 固定层/动态层命名定稿
- blueprint schema 增加 tool objects
- strategy/source/readiness 字段统一

### M2. Skills 显式策略化

- 把现有 search + generate 串联抽象成显式 skill strategy
- 增加 provenance 与 strategy 决策输出

### M3. Tools Catalog 与 Readiness

- 引入 `tool_catalog/tool_bindings/tool_readiness`
- 实现实例化期本地搜索与 readiness probe

### M4. 在线搜索接入

- skills/tools 的 online search provider 抽象
- 在线搜索结果结构化落盘

### M5. 执行期 Tool Broker

- 新增 tool broker
- 执行期记录 tool events、artifacts、budgets、checkpoints

### M6. 测试与优化闭环

- simulation suite 扩展
- ledger 驱动的 skill/tool proposal
- rollout gates 纳入新的验证维度

## 14. 代码改动建议

优先修改：

- `runtime/opentower_cli/company_builder.py`
- `runtime/opentower_cli/collaboration_kernel.py`
- `runtime/opentower_cli/workflow_executor.py`
- `runtime/opentower_cli/api_server.py`
- `docs/platform/schemas/blueprint.json`

建议新增：

- `runtime/opentower_cli/tool_registry.py`
- `runtime/opentower_cli/tool_resolver.py`
- `runtime/opentower_cli/tool_broker.py`
- `docs/platform/schemas/tool-catalog.json`
- `docs/platform/schemas/tool-readiness.json`

## 15. 当前阶段的落地顺序

建议按下面顺序推进，避免返工：

1. 先落固定层/动态层边界与统一 schema
2. 再把 skills 的 search/generate 决策显式化
3. 再补 tools 的 catalog/binding/readiness
4. 再接在线搜索
5. 最后接执行期 tool broker 和优化闭环

## 16. 完成标准

这一轮落地完成的标志是：

- 用户可以从 brief 一键生成公司
- 生成结果中明确区分平台固定层与公司动态层
- company skills 可以在本地搜索、在线搜索、生成之间做显式决策
- company tools 可以在本地搜索、在线搜索、生成绑定之间做显式决策
- 所有决策都有 provenance、validation、readiness 和 governance 记录
- 后续检索、注册、测试、优化有统一主链，不再分散在孤立脚本和隐式逻辑里
