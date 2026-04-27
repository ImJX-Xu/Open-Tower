# OpenTower：按你的要求，一键生成你的公司

## 项目是什么

如果用一句面向用户的话来介绍，OpenTower 是一个“按你的要求，一键生成你的公司”的系统。

你给出业务 brief、目标、约束和风格偏好，系统会自动识别适合的公司 operating model family，生成组织 blueprint，实例化一个可以运行的公司，并让它进入对应的多智能体 operating loop。

对外，它是“一键生成你的公司”的产品体验；对内，它不是把几个 Agent 临时串起来，而是把“从业务简报到组织生成，再到实例化运行、跨角色协作、证据校验、工件管理”的整条链路做成一个可重复运行、可审计、可扩展的系统。

当前版本已经具备这样一条核心路径：

1. 从用户提供的业务 brief 出发，识别适合的公司 operating model family
2. 生成该公司的 blueprint
3. 实例化一个隔离的公司运行时
4. 按 family-specific operating loop 派发和执行多智能体工作流
5. 把运行中的关键状态写入 authoritative shared state，而不是只留在对话上下文里

所以它本质上更接近一个“多智能体公司操作系统”，只是对用户呈现为“你提要求，我来生成并运行这家公司”的入口，而不是一个单纯的 prompt orchestration demo。

## 平台固定层与生成公司层

为了把“生成平台”和“生成出来的公司实例”分清，当前项目应该按两层来理解：

- 平台固定层：由开发者逐步沉淀的 family taxonomy、reference library、角色母版、skill 母版、预算/治理/证据/回放规则组成，是 OpenTower 的稳定底座。
- 生成公司层：根据用户 brief、family、reference 和运行结果生成的 blueprint、company skill catalog、company org version、generated definitions 以及后续动态优化结果，是每家公司自己的实例状态。

游戏、影视、金融不应该被理解成 OpenTower 的最终产品边界，而应该被理解成当前平台固定层里已经沉淀好的三套高细节模板。后续新增公司 family、company skills 和 company tools，都应该以固定层为母版，在实例层按需搜索、生成、适配和优化。

## 当前已经实现的主要能力

下面这些能力，都是为了支撑“按你的要求，一键生成你的公司”这条叙事，不让它停留在一个只能演示一次的包装层。

### 1. 公司架构发现与 blueprint 生成

用户可以从业务 brief 出发，先做架构发现，再生成 blueprint，而不是直接硬编码部门结构。

当前平台固定层里最成熟的三套高细节模板包括：

- `interactive_product_studio`：当前主要对应游戏 / 互动产品样板
- `regulated_analysis_risk`：当前主要对应金融 / 风险分析样板
- `narrative_content_studio`：当前主要对应影视 / 内容工作室样板

另外，taxonomy 和 rollout control 中已经预留了 `project_delivery_firm` 与 `operations_heavy_operator` 两个扩展方向，用于后续受控扩展；它们不应该和前三套高细节模板混成当前对外主叙事。

生成出来的 blueprint 已经包含：

- org graph
- role charters
- decision rights
- review gates
- evidence contract
- policy constraints
- operating loops
- operating loop templates

并且这些结构已经有严格校验，不是只生成一个“看起来像样”的 JSON。

当前版本里，company-specific skill catalog、skill graph、review gates 和 generated skill definitions 已经进入主链路；company-specific tool catalog、tool search、tool binding 与 tool readiness 则是下一阶段要补齐的能力。

### 2. 公司实例化与隔离运行

每个公司都可以被实例化成一个独立 runtime root，拥有自己的：

- blueprint snapshot
- org version
- lifecycle metadata
- logs
- transcripts
- outputs
- artifacts
- memories
- collaboration-kernel state

这意味着不同公司的运行数据不会默认混在一起，适合后续做并行运营、回放、治理和审计。

### 3. 多智能体 workflow dispatch 与执行

当前已经支持：

- 查看组织层级
- 查看 agents
- 查看 skills
- 查看 workflow
- 在 terminal 里通过对话和 slash 命令操作整个系统
- 按 skill 派发任务
- 使用 `--execute` 真正执行 handoff chain

当前 CLI 里已经可用的核心命令包括：

- `hierarchy`
- `agents`
- `skills`
- `workflow`
- `console`
- `discover-architecture`
- `create-company`
- `instantiate-company`
- `dispatch`
- `budget`
- `performance`
- `artifacts`
- `memory`
- `governance`
- `propose-write`
- `review-write`
- `apply-write`

### 4. family-specific operating loops

当前版本已经不再把所有公司都当成同一种 generic lifecycle。

对生成型公司，系统会把 workflow 绑定到 family-specific operating loops，并在运行时显式持久化：

- `selected_family`
- `loop_id`
- `stage_id`
- `cycle_id`

这意味着 product、content、regulated、delivery、operations 这些公司，运行语义已经开始分化，不再只是“换个部门名字”的同构流程。

### 5. authoritative collaboration kernel

系统已经实现了 collaboration kernel，把多智能体协作中的关键共享状态落到结构化记录里，而不是只靠 prompt 传递。

当前已覆盖的 authoritative record 范围包括：

- objective
- backlog item
- policy record
- org shape record
- approval record
- artifact record
- KPI snapshot
- run outcome

这为后续做审计、回放、治理、评分、reorg 提供了基础。

## 我们如何应对多智能体工作流里的常见问题

这部分是当前项目设计里的重点，因为如果这些问题处理不好，“一键生成你的公司”就会退化成一个只能展示、不能稳定运行的 demo。

### 多个智能体之间的数据如何同步

我们的思路不是让 Agent 之间直接通过自由文本互相“记住”状态，而是把关键共享数据写入 collaboration kernel。

具体做法：

- 用 typed records 表达共享状态，而不是只保留自然语言上下文
- 用 append-only event log 记录状态变化
- 用 materialized views 提供可读的当前状态
- 在 dispatch、execution、artifact review、governed write 等关键节点回写 authoritative state

这样做的好处是：

- 多个 Agent 读的是同一份 authoritative shared state
- 可以追溯是谁、在什么时候、对哪个对象做了什么变更
- 可以避免“后一个 Agent 不知道前一个 Agent 实际改了什么”的隐性丢状态问题

### 遇到冲突怎么解决

OpenTower 没把所有冲突都简化成 last-writer-wins。

当前的思路是按对象类型定义不同冲突策略，例如：

- mergeable planning
- serial controlled
- append-only artifact
- append-only observation
- regulated high-risk

当多个 Agent 对同一对象发起写入时，系统会根据对象类型和 family policy 决定：

- 直接合并
- 排队等待 review
- 阻止写入
- 升级到治理流程

同时冲突本身会被记录成 conflict record，带有：

- actors
- affected object
- competing intents
- resolution path
- status

所以冲突不是“悄悄被覆盖”，而是显式可见、可追踪、可审计。

### 短期上下文、长期知识、历史经验怎么分层管理

多智能体系统里，另一个常见问题是所有记忆混在一起，最后既污染当前任务，也难以判断哪些知识还是有效的。

当前项目使用了四层 memory：

- `working`
- `episodic`
- `semantic`
- `archive`

设计思路是：

- working 用于当前运行态上下文
- episodic 保存已完成 run 的阶段性经验
- semantic 保存可复用、已批准的稳定知识
- archive 用于长期归档，不默认进入活跃上下文

另外，semantic memory 还做了 currentness 管理：

- 同一 subject 的旧版本会被 supersede
- authoritative retrieval 只应使用当前有效版本
- retrieval 会记录 provenance，避免“拿了什么知识、为什么拿、是否可用于 authoritative write”不可追溯

### 如何避免多智能体“讲得很好，但状态不可信”

这是多智能体工作流里最常见的问题之一。系统里如果只有漂亮的对话，没有可验证证据，就很难真的进入公司级运行。

OpenTower 当前采用 evidence-gated completion 的思路：

- run 不会因为 Agent 说“完成了”就自动 completed
- 系统会检查 required evidence
- 系统会检查 required reviews
- 系统会校验 artifact 是否真实注册且属于该 run
- review 必须能指向 exact artifact versions

当前 run state 已经有明确状态机，例如：

- `awaiting_evidence`
- `review_required`
- `blocked`
- `completed`

这能显著降低“没有证据就完成”“引用了错误工件还通过 review”这类问题。

### 多模态工件怎么管理，怎么保证 review 针对的是正确版本

多智能体系统一旦进入实际业务流程，输出物就不只是文本，还会有：

- transcript
- report
- document
- log
- image / deck / spreadsheet / media 等扩展工件类型

当前项目已经把 artifact plane 做成了独立能力：

- artifact registry
- lineage
- content fingerprint
- lifecycle events
- feedback records
- correction queue
- artifact-specific review history

核心思路是：

- 所有关键工件必须先进入 authoritative registry
- review 针对 exact artifact version，而不是“一个模糊的文件概念”
- feedback 和 correction 也要能追溯到具体 artifact lineage

这对多智能体系统特别重要，因为很多错误并不是“没产出”，而是“产出的是错版本、旧版本、外部未登记版本”。

### 多智能体运行怎么控制成本和资源

当前系统已经有 budget 预检和 usage tracking，不是等跑完之后再看账单。

目前预算控制支持按不同 scope 观察和约束，例如：

- company
- workflow
- agent

系统会在关键执行前做 preflight，并在执行后回写 usage。这样后续做：

- 预算告警
- degrade
- gate
- hard stop

就有了结构化基础。当前这部分底层能力已经在，并且已经补上了基础版 performance / scorecard CLI；后续还会继续补可视化面板、API parity 和更细的 agent 成本视图。

### 不同公司 family 的流程为什么不能共用一套模板

因为多智能体的协作问题，不只是“谁先做谁后做”，还包括：

- 哪些阶段需要证据
- 哪些阶段需要 review
- 哪些对象是高风险写入
- 哪些循环是公司运营主节奏

所以当前项目已经让 generated company 必须声明并校验：

- `operating_loops`
- `operating_loop_templates`
- 与之对齐的 `skill_catalog`
- 与之对齐的 `skill_graph`
- 与之对齐的 `review_gates`

也就是说，family-specific loop 不是展示层概念，而是 runtime binding 的一部分。

## 当前用户可见的使用方式

从产品叙事上看，当前项目对外应该被理解为“一键生成你的公司”。

从当前 CLI 形态看，这个“一键”在内部仍然拆成几个明确阶段，便于调试、治理和审计：

### 在 terminal 里用对话和 slash 命令进入系统

```bash
python -m opentower_cli console --company-root <company_root> --provider ollama --model qwen3:8b
```

进入后既可以直接输入 slash 命令：

```text
/commands
/show dispatch
/workflow --department <department_id>
```

也可以直接输入自然语言，把一句需求路由成一个现有 CLI 子命令：

```text
为这个公司执行一次游戏核心循环规格工作流，并直接运行
```

### 启动 JSON API control plane

```bash
python -m opentower_cli serve-api --host 127.0.0.1 --port 8765
```

如果你需要把 discovery、instantiate、dispatch、inspect、reorg、replay 这些生命周期操作接到脚本、测试框架或外部 operator 工具上，这个入口就是当前项目对外的标准 JSON control plane。

### 发现适合的公司 family

```bash
python -m opentower_cli discover-architecture --brief-file examples/company-brief.json
```

### 从 brief 生成 blueprint

```bash
python -m opentower_cli create-company --brief-file examples/company-brief.json --dry-run --output production/blueprints/example.json
```

### 从 blueprint 实例化公司

```bash
python -m opentower_cli instantiate-company --blueprint production/blueprints/example.json
```

### 查看某个公司实例下的 workflow

```bash
python -m opentower_cli workflow --company-root <company_root> --department <department_id>
```

### 派发并执行一个 workflow

```bash
python -m opentower_cli dispatch --company-root <company_root> --department <department_id> --skill <skill_id> --objective "your objective" --execute
```

### 查看预算、记忆、工件和治理状态

```bash
python -m opentower_cli budget --company-root <company_root>
python -m opentower_cli memory --company-root <company_root> --layer semantic
python -m opentower_cli artifacts --company-root <company_root>
python -m opentower_cli governance --company-root <company_root>
```

## 当前项目的边界

从用户角度看，当前版本已经不是“只有 demo 的原型”，但也还没有完全走到最终形态。

已经完成的，是：

- 架构发现
- blueprint 生成
- 实例化
- authoritative collaboration kernel
- conflict / memory / budget / evidence / artifact / loop binding 这些关键底座
- performance scorecards 与过滤查询
- JSON API control plane
- reorg governance / org history
- reference promotion / inspection
- replay / resume / incident handling
- deterministic lifecycle simulation / rollout gates

还在后续计划中的，包括：

- visual performance dashboard / 更直观的长期趋势分析
- 更细的 per-agent runtime duration / remaining allowance / operator analytics
- 更完整的 packaged operator docs、教程和对外发布面

## 总结

如果只看外部包装，OpenTower 是“按你的要求，一键生成你的公司”。

但它真正做的，不只是“生成一个组织结构图”，而是把这家公司背后的协作状态、证据要求、冲突处理、工件治理、记忆分层和 family-specific operating loops 一并生成并运行起来。

它当前试图解决的是：当多个智能体要长期协作、共享数据、产生工件、经历 review、面对冲突、受到预算约束、还要被审计时，系统应该怎样设计，才能让“生成你的公司”不只是一个好听的说法，而是真能落地的 workflow platform。

当前版本已经把这条路上最关键的基础层打出来了。后续工作的重点，不再是把缺失的主能力补上，而是把 visual dashboard、operator analytics、文档包装和对外发布体验继续打磨，让这个“一键生成你的公司”的叙事更完整。
