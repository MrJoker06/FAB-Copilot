# 值班助手 Playbook 迁移验收

2026-11-29，实施分支为 `feat/pe-ee-duty-workspace`，代码基线为 `98c5615`。同时保留工作树里的 MOD-026 与质量门改动。任务及阶段条件见[已评审方案](../duty-assistant-playbook-transition-plan.md)。

## A · 基线与消费者

基线在 WSL 执行 `tests.test_named_planner`、`tests.test_litho_cpk_skill`、`tests.test_duty_answer_evidence` 和 `tests.system.test_sessions_streaming.DutyChatRegressionTests`，25 项通过。以下记录取自当时的实际 Planner、策略和回归夹具。

| 旧声明 | 可复核场景 | 输出或约束 |
| --- | --- | --- |
| PB-CAPABILITY-001 | 光刻日期范围内的能力异常。Skill 各运行一次 Ready 和 Loop | 五项工具，查看者不访问来源 |
| PB-YIELD-001 | CMP 良率下降 | 区分制程范围与跨厂指标背景，保留分母约束 |
| PB-EQUIPMENT-001 | 刻蚀设备故障分析 | 设备健康、事件、传感器、影响和来源 |
| PB-FAB-001 | 查询制造改善优先级 | 有范围依据才形成跨源诊断。产品范围不可统一过滤时先澄清 |
| PB-LOT-001 | 追踪 `LOT-DUTY-001` | 保留身份、加工路由及同批次异常范围 |
| PB-SOP-001 | 查询 CMP 或刻蚀规范 | 正式知识与历史案例分开，使用来源及定位字段 |
| PB-DEFECT-001 | CMP 缺陷分布及设备关联 | Pareto、异常与设备证据。相关性只能支持假设 |
| PB-DUTY-ALARMS 与 PB-DUTY-CPK | 单台 CMP 设备按日查询 | 空记录、来源失败与部门拒绝分别呈现。班次无数据能力时，等待用户确认日期 |

运行消费者包括聊天准备阶段、光刻 Workflow、模型提示、离线与在线回答综合。读取者包括 API、流式 Trace 和持久会话。发布消费者包括 Skill／工具组合 Profile 和历史决策单元。现有回归按来源调用、范围、结果及拒绝行为核对，允许已批准的元数据迁移。 [基线回归](../duty-chat-regression-plan.md) · [原迁移记录](mod-031-validator.md)

## B · 普通查数与跨轮追问

- 单机台报警及 Cpk、Lot 身份和 SOP 查询使用具名计划。报警追问读取紧邻、已授权且成功的报告的机台与日期，再查同范围的明细，按原始原因文本计数，明确并列、缺失原因和来源上限。旧的“确认某日全天”回复仍可从历史澄清恢复。未知班次先追问，空记录、失败与拒绝分别回答。
- Cpk 的 `get_process_capability` 新增可选 `equipment_id`。SQLite 在来源查询中按机台绑定参数，并通过现有快照校验核对来源和结果范围。默认工具目录的版本化快照仅因该可选输入更新 Schema 指纹。
- 工具执行继续经过同一 Dispatcher 和权限、范围及预算校验。SOP 仍用现有知识源契约分开检索正式资料及历史案例。聚合使用当前来源读取到的完整明细，未引入额外存储。

## C · 技能发布与执行

- 光刻 Skill 的 Workflow 直接从共享证据要求构造计划，保留五项工具、周趋势与证据版本，并可在 Ready 和 Loop 中复验。
- 部署方可通过 Python 包的 `fab_agent.workflows` 入口部署受控 Workflow，提供版本、适用请求匹配、计划和证据校验。已部署实现可由管理员通过现有能力目录注册关联 Skill 包。包声明 Workflow 和证据策略的精确版本，以及 Tool 依赖及适用范围。手动和自动选择使用相同的已发布状态、部门授权和依赖校验。多个已授权技能同时适用时，请工程师手动选择。
- 合成 CMP 报警 Skill 在同一 HTTP 接口注册，验收了可见性、手动、自动、禁用和撤权。普通 Skill 服务的职责仍以可信部署的 Workflow 约束为准。

## D、E · 当前链路与历史兼容

默认聊天的计划、Trace 与综合使用实际执行步骤、证据来源及 Skill 信息。初版切换了默认装配，仍由通用 Runtime 携带空的 `domain_playbook` 对象，并在兼容分支调用旧提示函数。下面的收尾记录说明了这些依赖的迁移位置。

阶段 A 单独提交。B 至 E 的聊天装配、策略和兼容元数据需要一起切换，因此合为一次实现提交。既有 MOD-026 和质量门工作树改动保留原提交范围。

## 测试记录

| 验证 | 结果 |
| --- | --- |
| 值班聊天、光刻 Skill、装配与发布、证据、历史回读、制品安装、冻结契约 | WSL CPython 3.11.15 和 Windows CPython 3.13.5 各通过 99 项。覆盖第二个 Skill 注册与撤权、旧 Session 重启后回读，以及仓库外新环境安装 |
| 最终兼容回归 | 两个平台各通过 66 项。覆盖默认具名工具路径、Loop 重复调用及 SQL 拒绝、旧行为契约、独立光刻 Skill、试点聊天 |
| 暂存版本独立导出 | WSL 从暂存区导出到空目录，18 项通过。源码制品可重复制备，新增规划模块共使制品持有 316 个源码和资源成员 |
| 历史 Playbook 评估 | WSL 12/12 通过 |
| 默认工具迁移检查、仓库与两套边界检查 | 通过，受管源码 312 个，模块边界 0 错误 |

首轮回归发现报警证据组意外包含传感器调用，改为只准入设备事件时间线。第二个 Skill 暴露了装配对光刻专用属性的依赖，统一为通用的策略引用。扩展回归还补齐“有没有报警”问法、保留旧版提示与计划元数据，并将 Loop 用例改到当前真实的开放规划入口。Windows 扩展测试仍出现 SQLite 连接清理警告。

本次用合成业务数据、离线脚本化模型及现有权限夹具验收。开放 Loop 仍使用既有授权能力边界。量化 Qwen 对陌生组合问法的选择、真实 MES／SOP 数据与班次粒度仍待企业现场验收。完整质量门留待稳定版本确认。

## D、E 收尾 · 通用 Runtime 解耦

以 `4895ec3` 为起点。准备阶段接收一份已生成的执行计划、提示内容及绑定该计划的证据校验函数。模型阶段按顺序添加提示，Ready、Loop 和离线回答共用该校验函数。默认装配按 Tool 查询的证据声明或已授权的 Workflow 绑定策略。

- 默认值班装配启动时无需加载旧目录，模型提示和新结果退出 `domain_playbook`。计划序列化保留可空的 `playbook_id` 和 `playbook_version` 字段以兼容现有计划读取端。
- 历史选择、提示、审计字段与原工具拒绝文案由显式兼容装配提供。旧模板及数据仅用于历史回放、离线评估或已有兼容消费者。旧会话可继续读取。
- 已部署 Workflow 的 Python 接口由 `build(question, route)` 返回 `ExecutionPlan`，证据校验通过 `evidence_validator(plan, observations)` 执行。光刻试点、第二个测试 Workflow 和仓库外交付入口已迁移。若另有自定义插件采用上一版接口，需要更新 Python 插件实现。Skill 包的 manifest 和策略版本引用沿用现有格式。

WSL CPython 3.11.15 和原生 Windows CPython 3.13.5 各通过 278 项定向测试，覆盖默认模型请求、Ready／Loop、无模型时的回退、历史会话回读、Skill 权限及仓库外工具和 Skill 安装。下列命令使用各平台虚拟环境，禁用项目和工作区 `.env` 加载，并隔离运行数据库与日志。

```bash
python -m unittest \
  tests.test_default_native_runtime tests.test_domain_playbooks tests.test_duty_answer_evidence \
  tests.test_agent_runtime_boundaries tests.test_legacy_agent_assembly tests.test_agent_synthesis_boundaries \
  tests.test_loop_guard tests.test_loop_dispatcher tests.test_agent_loop_split \
  tests.test_model_gateway_port tests.test_modularization_baseline tests.test_litho_cpk_skill \
  tests.test_skill_evidence_policy tests.test_runtime_convergence_acceptance tests.test_skill_standard \
  tests.test_context_resolver tests.test_skill_agent_assembly tests.test_skill_release_assembly \
  tests.test_skill_releases_portable tests.system.test_sessions_streaming tests.test_module_release_install.ModuleReleaseInstallTests.test_delivery_copy_installs_real_tools_and_skill_in_isolated_venv \
  tests.test_trace_replay tests.test_ready_execution_benchmark tests.test_audit_policy
```

- WSL 仓库、模块边界及默认工具迁移检查通过。扫描通用 `app/agent_runtime/` 源码未发现 Playbook 引用，专门承接旧调用的 `compatibility.py` 除外。新进程构建默认装配时未导入旧模板目录。旧 Playbook 黄金集 12/12 通过。
- WSL 分别在当前工作树和仓库外的 `4895ec3` 导出树运行 `python scripts/modularization_baseline.py --mode capture --skip-performance --behavior <临时路径>`，生成的行为文件逐字节相同。使用更早的固定快照直接比较仍有既有漂移，例如后续加入的模型思考档位和共享资料 API，固定快照未更新。
- 首轮定向测试暴露了仍在解包旧 Workflow 返回值的测试夹具和历史工具拒绝文案差异。修正了夹具调用，由显式兼容装配恢复旧文案。双平台并行时出现共享审计日志轮换冲突，最终结果使用不同的状态目录和日志目录复验。Windows 仍出现已记录的 SQLite 连接清理警告。
- 本轮完成通用 Runtime 的 Playbook 残留清理。企业现场验收继续由 Issue #6 跟踪，完整质量门留待稳定版本确认。

## 复查后的兼容逻辑清理

- 默认装配直接绑定通用计划的 Ready 综合和回退。历史装配仍能为旧证据策略映射 `PB-DUTY-*`。运行结束事件使用计划、证据和工具信息。显式旧版回放仍通过原来的选择及规划事件记录旧模板标识，已持久化的计划字段和历史会话继续可读。
- Validator 的 `EvidencePolicy` 参数名改为 `policy`。删除了旧选择结果中已无生成方的空占位状态，并从边界台账移除兼容门面对旧装配的一条导入。
- 光刻 Skill 的验收场景移除 `expected_playbook`，测试直接对照实际计划里的工具、必需证据以及 Workflow／策略版本。带更新资源的 Skill 包为 `2.0.1`。固定旧版 Skill 引用的部署如需采用此版本，应选用 `2.0.1`。
- `quick` 与 `full` 都接入默认具名工具迁移检查和当前 Runtime 的 Python 回归。Playbook 黄金集、Ready 基准与 Trace 回放继续用于历史契约检查。

在上节命令追加 `tests.test_evidence_validator tests.test_evidence_policy_v2 tests.test_quality_gate tests.test_litho_cpk_portable tests.test_capability_directory`。WSL CPython 3.11.15 和 Windows CPython 3.13.5 各通过 324 项。仓库和模块边界检查通过，受管文件 312 个，错误为零。WSL 的三个历史评估分别通过 12/12、3/3 和 7/7。按上节命令再次对照 `4895ec3`，行为文件逐字节一致。Windows 仍出现 SQLite 连接清理警告。此次验证使用定向测试，完整质量门和企业现场验收仍待对应条件满足。
