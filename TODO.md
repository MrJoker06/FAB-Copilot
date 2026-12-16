# Fab Insight Agent TODO

状态核对：2026-11-17，`feat/pe-ee-duty-workspace`，起点为 `experiment/parallel-platform` 的 `dcca19f`。本入口只列未完成任务、可选候选与索引；已完成任务及验收见[完成索引](docs/todos/completed.md)，历史施工顺序见[执行历史](docs/todos/execution-history.md)。

产品任务共 228 项：已完成 183、未完成 45（用户暂缓 2、企业级暂缓 43）；另有 4 项 OPTIONAL，不计入主统计。未完成定义在分类清单，已完成定义在对应归档，统计口径见[完成索引](docs/todos/completed.md)。模块化另计，未完成 6 项。

## 当前安排

**2026-12-15 · 值班知识与交接（实施中）**　[完整改造方案](docs/duty-knowledge-and-handover-plan.md) · [liteRAG 请求与验收契约](docs/literag-integration-contract.md) · [专项待办](docs/todos/rag-knowledge.md#值班知识与交接专项) · [执行顺序](docs/todos/execution-plan.md#值班知识与交接执行顺序)。已在开发候选接入 iframe 与检索适配、聊天图片和部门交接，停用个人文档入口并保全旧资料。见[离线验收记录与现场前置条件](docs/reports/duty-knowledge-and-handover.md)。公司 RAG、真实视觉盲测和现场切换尚未执行。10 个阶段独立验收，不改变下列已确认队列、产品统计或内网基线。

**2026-12-12 · 值班数据与工程分析**　[方案](docs/fab-duty-data-architecture-plan.md)已确认。[FAB-P0-1 指标与展示](docs/reports/fab-p0-1-metrics.md)本地离线通过，完成 1/9 个阶段、3/20 个子任务。下一项为 **FAB-P0-2a 来源覆盖**。详见[分阶段待办与验收](docs/todos/enterprise-data.md#值班数据与工程分析)和[执行顺序](docs/todos/execution-plan.md#值班数据与工程分析执行顺序)。专项单列，不计入现有产品、OPTIONAL 或 MOD 统计。

2026-12-06 值班助手已在原生 Windows 和 WSL 验收 P1 模拟工号登录与主部门识别、P2 个人管理员与部门支援、P3 对话持续授权及 P4 部门卡片、Tool 注册和 Skill 草稿发布。下一阶段 P5 需在公司环境联调账密与 Oracle。[P4 验收](docs/reports/duty-capability-cards-p4.md) · [P3 验收](docs/reports/duty-conversation-access-p3.md) · [完整开发方案](docs/duty-access-control-plan.md) · [阶段待办](docs/todos/identity-security.md#值班助手分阶段待办)

GitHub #2 第 3 项已在 PE / EE 分支集成 Tool / Skill 注册、部门范围和 Lot 分析会话授权。Skill 目录核对依赖和说明可见性。光刻 Cpk Skill 已支持值班聊天手动指定和按意图选择，并通过本地验收。企业身份授权继续由 GitHub #3 跟踪。见[目录验收记录](docs/reports/tool-skill-directory.md)与[聊天 Skill 验收记录](docs/reports/duty-chat-skill-execution.md)。

2026-11-23 权限开发分支 `feat/module-access-control` 实施首个本地验证场景。平台管理员可配置基础报表目录的部门范围并预览效果，操作和适用边界见[项目说明](docs/reports/module-report-access.md)。企业身份接入和 GitHub #3 的正式授权仍待实施。

2026-11-19 单项更新：GitHub #2 第 5 项实现请求类型与业务主题分离，见[路由报告](docs/reports/issue-2-intent-routing.md)。第 6 项移除新任务的整轮五档，加入按日期核对 Cpk 与报警的值班查数路径。班次和真实来源验收范围见[回答依据报告](docs/reports/issue-2-duty-answer-evidence.md)。产品与 MOD 统计口径沿用现有台账。

2026-11-18 单项更新：GitHub #2 第 4 项按“完整分离”实现，运行状态默认进入 `runtime`，个人上传状态/索引与历史 SOP/case 分库；旧数据使用带备份的显式维护入口，见[报告](docs/reports/issue-2-runtime-storage-separation.md)。不因此完成 MOD-025 或关闭整个 #2，既有产品统计不变。

2026-11-21 MOD-025 已完成。来源和状态接入、模型探针拆分及双平台验收见[实施报告](docs/reports/mod-025-adapter-integration.md)。

2026-11-18 用户确认：值班助手是后续持续优化的最高优先级，不仅是页面调整。本轮完成 GitHub #1 剩余的错误码对应、分类处理和 Tool 失败展示，见[错误码参考](docs/error-code-reference.md)及[验收报告](docs/reports/issue-1-error-standardization.md)。#1 的 Guardrail 已转移至 #3，仍未实现；#2、#3 与其他暂缓项不随本轮完成。

2026-11-17 用户最高优先级：PE / EE 值班工作区与根目录 `display_mock_data/` 展示资料已在 `feat/pe-ee-duty-workspace`（起点 `dcca19f`）完成，并追加报表目录管理、共享上传与原案例入口合并；验收与限制见[报告](docs/reports/pe-ee-duty-workspace.md)。不自动启动其他 MOD 或企业级任务，产品任务统计口径不变。

- MOD-026 已完成五个 Profile 的双平台独立演示、JSON 报告和手册。[演示验收](docs/reports/mod-026-module-demos.md)。模块化后续为 MOD-027 → MOD-028，恢复链 MOD-020 → MOD-021 → MOD-022 → MOD-023 按需求启用。[执行计划](docs/todos/execution-plan.md) · [模块化追踪](docs/todos/modularization.md)
- GitHub [#1](https://github.com/MrJoker06/FAB-Copilot/issues/1)、[#2](https://github.com/MrJoker06/FAB-Copilot/issues/2)、[#3](https://github.com/MrJoker06/FAB-Copilot/issues/3)维护其余改造方向；未实施项不因方向确认或本次归档而完成，不自动启动 LDAP、公司接入或 Live。

## 未完成任务入口

| 工作流 | 清单 | 未完成 | 当前安排 |
| --- | --- | ---: | --- |
| 身份与权限 | [清单](docs/todos/identity-security.md) | 7 | P1 至 P4 双平台本地模拟已验收。P5 待公司认证与 Oracle 联调 |
| 模型治理 | [清单](docs/todos/model-governance.md) | 4 | 企业级暂缓 |
| RAG 与知识库 | [清单](docs/todos/rag-knowledge.md) | 7 | 企业级暂缓，RAG-024 为 OPTIONAL。另有[值班知识与交接专项](docs/todos/rag-knowledge.md#值班知识与交接专项)待评审 |
| 企业数据 | [清单](docs/todos/enterprise-data.md) | 11 | 企业级暂缓 |
| 可观测性 | [清单](docs/todos/observability.md) | 6 | 企业级暂缓 |
| 前端与会话 | [清单](docs/todos/frontend-sessions.md) | 1 | UX-029 用户暂缓 |
| 部署架构 | [清单](docs/todos/deployment-architecture.md) | 8 | 企业级暂缓 |
| 测试质量 | [清单](docs/todos/testing-quality.md) | 1 | QA-010 远程 Live 用户暂缓 |
| Agent 架构 | [清单](docs/todos/agent-architecture.md) | 0 | AGENT-039 为 OPTIONAL |
| 代码可维护性 | [清单](docs/todos/code-maintainability.md) | 0 | REF-025、REF-026 为 OPTIONAL |
| Memory System | [清单](docs/todos/memory-system.md) | 0 | 无已排期任务 |
| 模块化（另计） | [追踪](docs/todos/modularization.md) | 6 | 保持原依赖及审核安排 |

## 维护规则

1. 分类清单只保留未完成任务的 `[ ]` 和未激活 OPTIONAL 的完整定义；完成后把 `[x]` 定义、历史方案和验收说明移入对应归档，核心清单只保留完成索引。
2. 只有任务本身实现并有验收证据才能完成；方案形成不代表运行能力完成。保留用户暂缓、企业级暂缓和 OPTIONAL 的区别，不自动激活。
3. 统计按当前分类清单与完成索引列出的归档分别计算；编号稳定，不把汇总表、执行历史或 GitHub 记录重复计数。
4. 执行顺序见[执行计划](docs/todos/execution-plan.md)；验证依据[测试策略](docs/testing-strategy.md)，历史报告不替代当前验收。文本保持 UTF-8/LF。
