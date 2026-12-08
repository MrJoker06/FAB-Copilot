# 值班聊天的 Skill 选择与执行

基线为 `feat/pe-ee-duty-workspace` 的 `48255b7`。关联 [Issue #2 第 3 项](https://github.com/MrJoker06/FAB-Copilot/issues/2) 和[开发清单](../duty-chat-skill-execution-plan.md)。

## 使用和运行行为

1. 在值班聊天点击「选择技能」，选择「光刻 Cpk 排查」的已发布包并应用。选择只用于下一次发送，可以在发送前恢复「按意图选择」。同步和流式聊天使用可选 `skill_id`，前端重试保留原选择。
2. 未手动指定时，现有意图解析和仲裁将**明确指向光刻制程的 Cpk 诊断**交给已注册且当前身份可执行的 Skill。模型辅助的上下文解析仍由现有流程处理。本试点只装配一个工作流，选择过程无需额外的模型请求。普通概念问答和无匹配请求沿用现有路径。
3. 光刻工作流沿用已有整站点口径，日期必须明确。请求指定单台设备或其他制程时，先请用户确认该 Skill 的范围。班次词和默认推定日期进入追问。后续仅对上一轮确实缺少的日期或光刻范围确认延续该 Skill。
4. 聊天成功或澄清时，回复与会话元数据记录选择方式、Skill 版本和工作流版本。真正的工具执行、数据来源、限制与引用由原有 Planner、Dispatcher、证据检查和结果存储提供。

## 权限与兼容

管理员仍在「工具与技能」中注册光刻 Cpk 包及制程能力周趋势工具。服务端按租户、角色、部门、登记状态和依赖版本检查，只有本次已装配的依赖进入 Skill 工具集合。同步与流式入口共用检查；执行、综合及缓存结果重试使用当前授权。普通聊天组装模型历史时过滤已撤权的 Skill 回答。历史页面和通用结果回读的企业授权沿用 [Issue #3](https://github.com/MrJoker06/FAB-Copilot/issues/3)。

附带 Lot 快照或回读已保存结果使用各自的请求入口。现有请求无需提供 `skill_id`，旧会话兼容。所有本地验收使用合成数据、测试身份、本地模型夹具或确定性降级。

## 验收

- 原生 Windows 会话系统测试 18 项与 Chromium 管理及无障碍用例 7 项通过。专项验证真实 Dispatcher、显式选择优先、时间追问和补齐、无匹配回退、依赖拒绝、撤权、原请求重试以及会话元数据。模型综合使用进程内响应夹具。
- WSL 原生文件系统的隔离副本完整离线质量门通过。Python 1629 项（3 项按条件跳过），7 个系统模块 96 项、44.6 秒，分支覆盖率 88%，Node 85/85，Chromium 47/47，模块边界 341 文件、零错误。
- 初轮完整门发现旧消息存储适配的重复响应只保证返回消息编号，新增检查曾直接索引正文。修正后 API 边界 14 项通过，再运行完整门通过。最终浏览器日志记录了本地 uvloop 的资源告警，浏览器断言全部通过。

## 2026-12-08 · Tool 与 Skill 装配第一批

开发起点为 `feat/pe-ee-duty-workspace` 的 `98e5c08e34bbf7d1f4dd15724849075e42a09f24`。在该提交的独立源码导出中，两平台都复现了两个问题。后台目录能读到 `read_lot_commonality_members` 版本 `1.0.0`，但聊天依赖检查返回 `SKILL_DEPENDENCY_UNAVAILABLE`。将没有证据策略的可信工作流传给装配清单会触发 `AttributeError`。在本批源码上，同一组输入均通过。

### 装配与授权

- `app/bootstrap/tool_definitions.py` 登记内置 Tool 的定义和绑定工厂。`capability_catalog.installed_tools()` 合并内置及已部署的 Tool 入口。Admin 目录、聊天检查和实际执行按同一份定义核对名称与版本。工厂产生的绑定必须引用已登记的定义。周趋势在内置表中登记为默认停用，原有后台授权仍然生效。
- 工程师能看见一项能力，仅说明目录允许展示。普通聊天沿用原有业务、知识或 Lot 工具集。激活可信 Skill 后，按工作流声明选择依赖，再与本轮路由、员工部门范围和管理员授权取交集。Dispatcher 继续检查范围、角色与预算。Lot 成员读取仍由结果库核对租户、所有者和引用。没有证据策略时报告 `not_configured`，充分性为 `null`。
- 受控工作流可通过 `clarification_questions` 指定缺什么及如何追问，`prepare_chat_input` 识别可承接的续答，`confirmed_inputs` 确认本次可用的具名输入。需要跨轮保留的条件由 `clarification_context` 返回。续答会复核身份、Skill 版本与工作流版本。光刻的日期粒度、整站点澄清和必需证据放在光刻工作流，仍能读取旧会话保存的日期。光刻周趋势步骤标记为可选，脱离必需证据覆盖率计算。包声明的依赖仍须已授权。
- 工程师仍可预览标准 `SKILL.md`。没有已部署受控工作流绑定的包无法通过聊天执行。用于验收的快照复核 Skill 及其 Python 入口只由测试在临时目录安装，产品目录没有新增默认 Skill。

### 工程师入口的验收结果

测试通过管理 API 登记独立发布包与成员 Tool，在同一测试身份的会话下创建并保存真实分析快照，然后调用 `/api/chat` 和 `/api/chat/stream`。工作流已由 Python 登记入口发现。成员 handler 在执行时读取到已绑定的 `snapshot-member-review`，路由断言排除了 `lot_commonality`。模型 HTTP 传输使用进程内响应，证据投影、Dispatcher、成员处理器与结果库存取均执行应用代码。

| 场景 | 实际结果 |
| --- | --- |
| 主组 `main`，腔体 `ch:GATE/ETCH:ETCH-07/CH-B` | 两种入口各调用一次成员 handler。命中 6、未命中 1、未知 1，分母 8。八条成员、记录引用与冻结样例逐项一致。G 为未命中，H 因缺少 chamber 字段保留为未知。 |
| 停用 Skill、撤销成员 Tool 可见部门、依赖要求改为 `==9.0.0` | 三种条件分别走两个 HTTP 入口，成员 handler 调用均为 0。响应无快照引用、成员记录和候选腔体，拒绝请求未写入会话历史。 |
| 其他所有者使用同一引用 | 真实结果库返回 `RESULT_UNAVAILABLE`，没有成员页或受保护的记录引用。 |
| 缺少 `analysis_ref` | 只追问引用，handler 调用为 0。下一轮提供引用后，流式回复沿用相同 Skill 与版本。 |
| 无工作流、日期与班次、光刻证据 | 标准说明可以预览，缺少绑定时调用返回 409。支持夜班的测试工作流保留跨午夜的 20:00 至次日 08:00；光刻遇到班次继续追问日期。光刻强制策略、Ready/Loop 与已保存会话的授权回归通过。 |

### 命令、范围与复验

Windows PowerShell 使用 `.venv-win\Scripts\python.exe`（3.13.5），WSL 使用 `.venv-linux/bin/python`（3.11.15）。最终定向回归在两平台各通过同一套 130 项测试。每行使用新进程，以 `tests.system.support.isolated_system_environment()` 预先将数据库指向临时快照。测试环境的 `FAB_PROJECT_ENV_FILE` 和 `FAB_WORKSPACE_ENV_FILE` 分别指向 `NUL` 和 `/dev/null`。

| 组 | unittest 选择器（模块前缀均为 `tests.`） | 数量/平台 |
| --- | --- | ---: |
| 装配、光刻与输出 | `test_default_tool_assembly`、`test_capability_directory`、`test_skill_standard`、`test_skill_agent_assembly`、`test_litho_cpk_skill`、`test_capability_trend_tool`、`test_skill_release_assembly`、`test_default_native_runtime`、`test_duty_answer_evidence` | 82 |
| 管理目录与权限 | 分进程执行 `test_duty_capability_cards`、`test_employee_conversation_access` | 4 + 7 |
| Lot | 分进程执行 `system.test_lot_commonality_api`、`system.test_lot_commonality_chat` | 17 + 4 |
| 同步、流式与历史 | `system.test_sessions_streaming` 中的 `SessionsStreamingSystemTests.test_duty_skill_sync_stream_and_revoke_use_actual_dispatch`、`SessionsStreamingSystemTests.test_verified_department_applies_to_tool_skill_retrieval_and_saved_results`、`SessionsStreamingSystemTests.test_legacy_session_history_survives_restart_and_is_read_once_for_new_chat`、`DutyChatRegressionTests.test_register_and_run_a_second_workflow_via_the_duty_catalog`、`DutyChatRegressionTests.test_duty_reg_04_cross_shift_is_not_widened_to_days` | 5 |
| 运行时装配与失败传播 | `test_runtime_convergence_acceptance` | 11 |

单组复验示例，换入相应平台的解释器和上表的完整选择器。

```bash
python -B -X utf8 -c "from tests.system.support import isolated_system_environment; isolated_system_environment(); import unittest; unittest.main(module=None)" -v tests.system.test_lot_commonality_api
```

从干净的交付源码树 `807bcf2b5b1b2f54884f6e09b3449acbea7f8bbe` 导出到仓库外。分别在 Windows 和 WSL 的新目录执行以下命令，其中 `<交付>`、`<验收>` 和各演示的工作目录为互不重叠的新目录。

```bash
python scripts/build_module_release.py --build-id tool-skill-b1-807bcf2b --output <交付>
python -I <交付>/verify_module_release.py --delivery <交付> --work-dir <验收> --report <结果.json>
python -I <交付>/verify_module_release.py --delivery <交付> --demo tool_sources --work-dir <工具演示> --report <工具.json>
python -I <交付>/verify_module_release.py --delivery <交付> --demo skill_release --work-dir <技能演示> --report <技能.json>
python scripts/build_portable_unit.py --output-dir <旧版单元> --verify
```

两平台各重建 5 个模块包、334 个成员。`tool_sources+skill_release` 组合安装通过，执行 44 个工具用例和两种 Cpk 模式。两个独立演示以及旧版七单元构建与独立复验均通过。逐字节比较起点与交付源码的 `TOOLS`、通用、知识及 Lot 目录，四份结果一致，条目数依次为 22、21、1、3。

WSL 的 `python scripts/check_repository.py`、`python scripts/check_module_boundaries.py`、`python scripts/check_modularization_boundaries.py`、`python scripts/check_default_tool_migration.py` 和 `git diff --check` 通过，受管文件 326，边界错误 0。开发中第一版新测试直接替换了旧 service 门面，检查器检出一项新增兼容消费者。将测试响应移至 HTTP 传输边界后通过，兼容例外清单无新增。Windows Ruff 对十个改动的 Python 文件使用相同配置比较，开发起点有 28 条提示，交付版本有 22 条，按文件、规则与提示计数均无新增项。

本次使用本地模拟身份和冻结加工样本。实名员工的部门查询仍执行既有的本轮范围校验，本次没有为其新增跨部门快照读取授权。完整稳定版质量门、浏览器、真实模型及企业系统未运行。离线包中独立的 `model_transport` 验收未提供 wheelhouse，记录为 `NOTRUN`。内网现场继续登记 B002。
