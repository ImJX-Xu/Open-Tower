# OpenTower 成果构想：一键生成你的公司

## 1. 一句话定义

OpenTower 不是一个固定行业的 Agent demo，也不是一个只会串 prompt 的多 Agent 编排器，而是一个可根据业务需求一键生成以 CLI 为核心的多智能体组织，并让这家公司持续运行、留下证据、接受治理和迭代优化的平台。

对用户来说，它像是“按你的要求，一键生成你的公司”。  
对系统来说，它是一套“生成公司并运行公司”的 Agent 公司操作系统。

## 2. 它想解决什么问题

过去很多 AI 产品解决的是“一个用户如何和一个模型对话”的问题。但真实工作里，尤其是复杂工作，很少是一个角色、一轮回答就能完成的。

真实工作的常见特征是：

- 需要多个角色分工
- 需要跨轮协作和交接
- 需要沉淀资料和上下文
- 需要工件版本和证据
- 需要 review、审批和责任边界
- 需要预算、风险与恢复机制

这也是多智能体和 agentic workflow 文献里反复出现的问题：模型可以看起来很聪明，但系统一旦进入长期协作，就会碰到状态漂移、证据缺失、对象冲突、工件版本混乱、治理无从落地等问题。

OpenTower 的目标不是否认这些问题，而是把它们正面纳入产品设计里，让“生成你的公司”不只是一个宣传语，而是一个能运行、能检查、能复盘的系统能力。

## 3. 这个项目到底是什么

可以把 OpenTower 理解成两层：

### 3.1 平台固定层

这是平台本身已经稳定沉淀的底座，包括：

- family taxonomy
- reference library
- 角色与 skill 母版
- 预算、证据、artifact、memory、checkpoint、governance 规则
- 搜索、生成、验证、优化的统一框架

平台固定层不是某家具体公司，而是“生成公司”的母版和规则集。

### 3.2 公司实例动态层

这是按用户业务需求生成出来的某家公司，包括：

- blueprint
- 组织结构
- 角色职责
- company skills
- company tools
- org versions
- memory
- artifacts
- run history
- performance ledger
- reorg proposals

动态层不是写死的。它可以被搜索、生成、实例化、运行、优化和治理。

## 4. 为什么说它是一键生成公司

用户侧的心智应该很简单：

1. 告诉系统你要做什么业务、目标、约束和偏好
2. 系统先判断你适合什么公司形态
3. 系统生成这家公司的 blueprint
4. 系统实例化公司运行时
5. 系统让这家公司按 operating loop 开始干活
6. 系统把过程、证据、工件、预算、review 和 checkpoint 全部记下来
7. 系统根据结果继续优化 skills、tools 和组织结构

所以你不是在调用一个“会回答问题的 Agent”，而是在调用一家可运行、可跟踪、可治理、可优化的 Agent 公司。

## 5. 当前已经沉淀的三个模板

当前平台固定层里最成熟的三套高细节模板是：

- 游戏模板
- 金融模板
- 影视模板

这三套模板不是产品边界，而是第一批高细节样板。它们的意义在于用三种组织逻辑完全不同的公司证明同一套平台可以：

- 生成不同公司
- 运行不同 workflow
- 治理不同风险结构
- 沉淀不同工件和证据

也就是说，游戏、影视、金融只是第一批模板，不是 OpenTower 只能做这三类公司。

## 6. 一家公司是怎么被生成出来的

OpenTower 的公司生成主链可以概括成下面这条路径：

### 6.1 业务需求输入

用户输入：

- business brief
- company goal
- regulation level
- delivery model
- artifact 类型
- 风格偏好

### 6.2 架构发现

系统根据 brief 做几件事：

- 选择合适的 company family
- 匹配 reference companies
- 给出 operating cadence、KPI profile、evidence profile
- 确定该公司需要的 control roles 和治理边界

### 6.3 Blueprint 生成

系统生成：

- org graph
- role charters
- decision rights
- skill graph
- review gates
- operating loops
- policy constraints
- evidence contract
- budget policy

### 6.4 公司实例化

系统把 blueprint 实例化为独立运行时：

- org version
- skill catalog
- generated definitions
- runtime root
- memory layers
- artifact registry
- budget ledger
- checkpoint space

### 6.5 运行

用户发起 objective 后，系统不会直接给一句答案，而是：

- 创建 run
- 选择 skill
- 组织多个角色按 handoff chain 协作
- 记录每次输出和中间状态
- 产出 transcript、final output、artifacts
- 进入 evidence/review/budget/checkpoint 链路

### 6.6 优化

公司不是一轮执行完就结束，而是会继续积累：

- episodic memory
- semantic memory
- performance ledger
- reorg proposals
- 后续 skill/tool 优化提案

## 7. 公司是怎么干活的

最直观的理解方式不是“让一个 Agent 干完所有事”，而是让不同角色按职责推进同一个 objective。

### 7.1 游戏公司

如果用户要的是一个新游戏方向，OpenTower 不应该只产出一句创意，而是调用整家公司：

- 方向角色锁定目标和玩家幻想
- 系统角色定义 loop、event contract 和实现边界
- 程序角色给出实现路径和依赖
- QA 角色补充测试场景和验收证据

最终产出的不是一句泛泛建议，而是一组可交接、可审查、可复盘的工件。

### 7.2 金融公司

如果用户要的是市场分析或投资判断，OpenTower 不应该把研究、风控、执行混在一个角色里，而是：

- 研究角色建立宏观与行业框架
- 组合角色提出可交易假设
- 风控角色做挑战与压力测试
- 合规与执行角色补充边界与操作路径

这意味着最终结果不是“一个金融问答答案”，而是一条带有研究、制衡、审计和风险约束的公司级工作流。

## 8. OpenTower 针对哪些问题做了哪些设计

### 8.1 从单 Agent 到公司组织

问题：

- 单 Agent 很难同时兼顾方向判断、执行细节、风险控制和审查

设计：

- org graph
- role charters
- decision rights
- handoff chain

### 8.2 从 prompt-only 到 authoritative state

问题：

- 多个 Agent 长期协作时，隐藏在 prompt 里的状态容易漂移

设计：

- authoritative records
- materialized views
- append-only events
- explicit ownership

### 8.3 从“说完成了”到 evidence-backed completion

问题：

- 只靠模型自述很难证明工作真的完成

设计：

- required artifacts
- required reviews
- evidence contract
- review gates

### 8.4 从文本结果到工件治理

问题：

- 多轮协作会生成大量 transcript、log、document、image、report，容易版本混乱

设计：

- artifact registry
- lineage
- fingerprint
- feedback/correction queue

### 8.5 从短期上下文到记忆分层

问题：

- 只靠当前对话上下文无法支撑长期运转

设计：

- working memory
- episodic memory
- semantic memory
- archive

### 8.6 从无限调用到预算与约束

问题：

- 多角色运行很容易在 tokens、时间、工具和 review 上失控

设计：

- company/workflow/agent 三级 budget
- provider spend
- runtime seconds
- external tool quota
- human review slots

### 8.7 从黑箱执行到检查点与恢复

问题：

- 工作流一旦中断，系统常常无法恢复，也无法解释中断前的状态

设计：

- checkpoints
- replay
- resume
- incident handling

### 8.8 从固定 demo 到公司生成平台

问题：

- 很多多 Agent demo 只能跑一个 repo-global 例子，无法面向任意业务生成公司

设计：

- architecture discovery
- blueprint compiler
- instance-scoped runtime
- reference library
- family-specific operating loops

## 9. Skills/Tools 为什么重要

OpenTower 后续最关键的一步，不是简单再补几个角色，而是把 company skills 和 company tools 一起纳入生成主链。

这背后有一个重要判断：

- 平台固定层的 skills/tools 是母版
- 公司实例动态层的 skills/tools 是可搜索、可生成、可优化的派生物

也就是说：

- 平台层定义“这类公司通常需要什么能力”
- 公司层决定“这家公司此时此地真正拥有什么能力”

未来真正的一键生成公司，不应只生成组织图和 skill 列表，还应同时生成：

- company skills
- company tools
- tool bindings
- readiness 状态
- validation 报告
- 后续优化提案

## 10. 当前版本与下一阶段

当前版本已经打通了这些关键能力：

- family discovery
- blueprint generation
- instance instantiation
- company skill catalog 生成与实例化
- memory / artifact / budget / checkpoint / governance 基础设施
- CLI / API control plane

下一阶段最关键的补全是：

- company tools 的本地/在线搜索与绑定
- skills/tools 的显式搜索/生成策略
- tool runner / tool broker
- retrieve/register/test/optimize 的统一闭环

## 11. 成果形态

如果这条路线完成，OpenTower 最终要交付的不是一组零散能力，而是一套完整成果：

- 一键生成公司的产品叙事
- 可实例化、可运行、可检查、可恢复的公司操作系统
- 平台固定层与公司动态层清晰分离的生成架构
- 可面向不同业务 family 扩展的 company generation pipeline
- 可逐步升级为真实 tool-enabled company 的执行基础设施

## 12. 总结

OpenTower 的核心主张可以概括为：

“我们不是在做一个更会聊天的 Agent，也不是在做一个只能展示一次的多 Agent demo。我们在做的是一套平台：用户给出业务目标，平台就按公司方式生成、实例化并运行一支 Agent 组织。这支组织有结构、有流程、有记忆、有工件、有证据、有预算、有治理，也有持续优化的能力。游戏、影视、金融只是第一批样板，真正的目标是让任何业务都能拥有一家公司，而不是只拥有一个模型。”
