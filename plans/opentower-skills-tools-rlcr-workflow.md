# OpenTower Skills/Tools + RLCR 推进工作流

## Goal Description

把现有的 `opentower-company-generation-skills-tools-plan.md` 从“总体落地计划”整理成“可执行工作流”，并把 skill 相关运行时架构先做一轮模块化收口，为后续 RLCR 推进和 skills/tools 主链开发提供更稳的实现边界。

这一轮的目标不是一次性把 skills/tools 全功能做完，而是先把推进顺序、交付边界、RLCR 接入点和 skill 模块边界固定下来。

## Workflow Overview

总 workflow 统一整理为：

`platform seeds -> skill architecture cleanup -> local/online search strategy -> generate/adapt -> bind -> instantiate -> execute -> retrieve/register -> validate -> optimize -> RLCR review gate`

对应到当前仓库，先按下面 5 个阶段推进。

## Phase 0. 固定层边界冻结

### Inputs

- `plans/opentower-company-generation-skills-tools-plan.md`
- `plans/opentower-platform-master-plan.md`
- 当前 `org/company.yaml` / `org/skills.yaml`
- 当前 `.claude/skills/*` 与 reference/runtime 代码

### Actions

1. 明确平台固定层与公司实例动态层的边界。
2. 固定当前首批高细节模板只是模板，不是产品边界。
3. 明确 skills/tools 都要区分：
   - 平台固定 seed
   - 公司实例生成/适配结果
4. 明确搜索策略枚举：
   - `local_search`
   - `online_search`
   - `hybrid_search`
   - `generate_only`
   - `search_then_adapt` / `search_then_bind`

### Outputs

- 统一术语
- 统一对象模型
- 统一后续实现顺序

### Acceptance Criteria

- 文档中不再混淆“固定平台层”和“公司实例层”
- 文档中不再把游戏/金融/短剧写成产品边界
- skills/tools 的策略模式和生命周期顺序被写清

## Phase 1. Skill Runtime Architecture Cleanup

### Goal

先把当前最分散的 skill 运行时逻辑模块化，做到高内聚、低耦合、易管理。

### Current Pain Points

- skill 校验逻辑散在 `config_loader.py`
- skill 查询/过滤逻辑散在 `engine.py`
- skill 定位逻辑又在 `runtime_service.py`
- 调用方多数直接拿原始 `dict` 做扫描，边界不清晰

### Actions

1. 新增统一 skill 运行时模块，例如：
   - `runtime/opentower_cli/skill_catalog.py`
2. 把以下能力收口到一个模块：
   - skill catalog payload 校验
   - required field 约束
   - skill 行过滤
   - skill 精确查找
   - workflow 视图过滤
3. 让 `config_loader.py` 只负责配置文件加载，不再承载完整 skill 业务逻辑。
4. 让 `engine.py` 和 `runtime_service.py` 通过统一 skill 模块拿数据，不直接自己扫原始 payload。

### Outputs

- skill 运行时边界清晰
- 复用点集中
- CLI / API / runtime 后续扩展 skills/tools 时不再继续复制 skill helper

### Acceptance Criteria

- skill 校验、过滤、查找不再分散在多个文件里各写一份
- `config_loader.py`、`engine.py`、`runtime_service.py` 对 skill 的依赖变成“面向统一模块”
- 相关 targeted tests 通过

## Phase 2. Skills/Tools Strategy Layer

### Goal

把“搜索还是生成”的决策抽象成显式策略，而不是隐式散落在 builder 里。

### Actions

1. 为 company skills 引入 strategy 字段。
2. 为 company tools 引入 strategy 字段。
3. 把 local/online/hybrid/generate 的选择依据写进 builder 流程。
4. 区分：
   - 理想需要的 tool
   - 当前环境已就绪的 tool

### Outputs

- `company_skill_catalog`
- `company_tool_catalog`
- `company_tool_bindings`
- `company_tool_readiness`

### Acceptance Criteria

- company skill/tool 都能解释自己的来源、策略和 readiness
- builder 输出里保留 provenance 和 validation 状态

## Phase 3. 实例化与运行期闭环

### Goal

把 skills/tools 从“定义存在”推进到“实例中可取用、可记录、可验证”。

### Actions

1. `instantiate-company` 写入：
   - skill catalog
   - tool catalog
   - generated definitions
   - readiness snapshot
2. dispatch / execute 前统一做 retrieve：
   - memory
   - references
   - current org version
   - tool readiness
3. execute 中注册：
   - run records
   - tool resolution events
   - artifacts
   - validation results

### Outputs

- 实例级 skills/tools authoritative state
- 运行中的 retrieve/register 闭环

### Acceptance Criteria

- 运行前能解释“为什么选这个 skill/tool”
- 运行后能解释“它用了什么、产出了什么、是否通过验证”

## Phase 4. Optimize / Reorg / Governance

### Goal

把技能与工具能力纳入持续优化链路，而不是一次生成后静止不动。

### Actions

1. 把 failed/missing/degraded tool readiness 纳入 incident / governance。
2. 把 skill 效能、artifact 质量、review 结果纳入 performance ledger。
3. 对低质量或不适配的 skills/tools 允许：
   - regenerate
   - rebind
   - optimize
   - propose reorg

### Outputs

- skills/tools 的优化闭环
- 与预算、证据、治理、reorg 的统一接入点

### Acceptance Criteria

- 低质量 skill/tool 不只是“报错”，而是能进入后续治理链
- reorg proposal 能引用 skill/tool 运行证据

## Phase 5. RLCR Integration Workflow

### Goal

让这条主链的推进方式适配 RLCR，而不是等功能做完后再补 review 流。

### Round Contract

每个 RLCR round 固定执行：

1. 读取 round prompt
2. 只做该 round 对应改动
3. 跑 targeted verification
4. 写 round summary
5. 过 RLCR gate
6. 根据 gate 结果继续下一轮

### Recommended Task Split

- Round A: skill runtime moduleization
- Round B: strategy layer schema and builder hooks
- Round C: instantiate/write/readiness integration
- Round D: retrieve/register/validation events
- Round E: optimize/governance/reorg linkage

### OpenTower CLI Entry

当仓库根已经收敛到正确 Git 边界后，推荐从仓库内启动：

```bash
python -m opentower_cli humanize-setup-rlcr --plan plans/opentower-skills-tools-rlcr-workflow.md --track-plan-file --skip-quiz
```

进入 loop 后，stop gate 继续用：

```bash
python -m opentower_cli humanize-gate
```

### Current Blocker

原先的 Git 边界问题已经解除：`D:\\Code\\opentowerBE` 现在已经初始化为独立 Git 仓库，可以单独承载 RLCR loop。当前剩余阻塞主要变成两类：

- `bitlesson-selector` 在当前 Windows Git Bash 运行时里还没有稳定跑通，需要单独修正工具链
- skills/tools 主链仍处于“先接入结构、后接入执行”的推进阶段，Round 0 只先落最小 tools 骨架

### RLCR Readiness Criteria

- plan/workflow 已固定
- 目标写集合清晰
- targeted tests 已能覆盖关键边界
- Git 根目录与项目边界一致

## First Execution Slice

第一刀建议固定为：

1. 完成 skill runtime moduleization
2. 补 targeted tests
3. 不改外部 CLI / API 语义
4. 再进入 strategy layer 设计

这样做的原因是：它风险低、收益直接，而且能为后续 skills/tools 主链减少重复逻辑。

## Implementation Notes

- `config_loader.py` 应该退回“加载器”角色，不继续做大而全的 skill 业务聚合。
- `engine.py` 应该聚焦 dispatch/workflow 语义，不承担 catalog 解析责任。
- `runtime_service.py` 应该依赖稳定 skill 边界，而不是自己再扫一次 payload。
- 后续如果继续扩展，优先新增 `tool_catalog.py` 与 `company_catalog.py`，而不是把 tools 逻辑继续塞回 skill loader。
