# 制造资产识别、路由与部门授权验收

2026-12-08，开发分支 `feat/pe-ee-duty-workspace`。本批从 `50a193416e5e0005aaf0cd448caa182ce380769e` 开始。模拟验证覆盖工程师实际使用的同步和流式聊天 API。现场登记的安装基线为 B002 `2148281fc7134cfbab5a5cabd39ccfa42fcf2a2f`。这一记录仅说明安装版本，现场设备、产品和部门归属应由主数据负责人提供。

## 范围与设计

此前 Router 使用设备前缀白名单和五个示例产品识别查询对象。员工报警入口另外从合成报警提供器读取机台与部门的对应关系。在起点导出树上，`MXR-77` 的识别结果为空，`GaN-R73` 的生产范围为 `unknown`。

现在通用 Router、Planner 的范围与追问、知识检索及文档自动标记共用 [制造目录](../../app/core/manufacturing_directory.py)。制程词汇可用于判断讨论主题。执行制造查询时，服务端还要核对登记的对象、归属和当前 Principal 的主部门或有效支援范围。初次核对先于附件读取和业务执行。具名 Tool 在 Dispatcher 再次检查实际参数的范围和调用时的归属。快照回读沿用其所有者、租户与会话校验。[聊天授权入口](../../app/bootstrap/department_chat.py) · [执行策略](../../app/bootstrap/default_tool_assembly.py)

### 部署方提供的目录

`FAB_MANUFACTURING_DIRECTORY` 接受当前操作系统上的绝对文件路径。正常配置缺省时没有现场目录。显式 `demo` 使用随包的合成目录，显式 `local_mock` 登录且省略目录设置时同样使用合成目录。设置为 `off` 可关闭目录。错误路径、损坏配置或不支持的版本进入无法核实范围的处理流程。应用只读该文件，目录更新可用原子替换，下次查询及执行时重新核对。已有历史回执缺少授权依据和可核实来源时仍保留为只读。[配置模板](../../.env.example) · [合成目录](../../app/demo_data/manufacturing_directory.json)

```json
{
  "schema_version": 1,
  "processes": [
    {"id": "CMP", "department": "ET", "aliases": ["研磨段"]},
    {"id": "CLEAN", "department": "WET", "aliases": ["WET", "湿法"]},
    {"id": "EPI", "department": "EPI", "aliases": ["外延", "MOCVD"]}
  ],
  "equipment": [
    {"id": "MXR-77", "process": "CMP", "aliases": ["磨机甲"]},
    {"id": "AQ-96", "process": "CLEAN", "aliases": ["湿洗乙"]}
  ],
  "products": [
    {"id": "GaN-R73", "department": "ET", "aliases": ["蓝晶七号"]}
  ]
}
```

上面是本次离线验收的具体输入。示例中由 ET 负责 CMP 机台仅用于验证配置生效。目录中的三个列表均须存在，每项有一个规范 ID，`aliases` 可省略。设备必须引用制程，引用可使用无歧义的制程别名。资产可指定责任部门，也可继承登记制程的部门。两处同时指定须一致。产品可直接声明部门。同名指向多个对象、归属冲突、缺少责任部门时，查询会要求确认。部门名称与制程别名发生歧义时，可在问题中注明“部门”或“制程”。现场须自行决定 CLEAN/WET 与 EPI 的登记，CMP 也可以由其他获准部门负责。生产侧数据接口沿用原有配置。现场部署应启用 `FAB_REQUIRE_VERIFIED_IDENTITY=true`，并通过服务端身份适配器提供已验证身份和部门。离线示例使用隔离实例。

## 工程师入口实测

| 输入与身份 | 实际结果 |
| --- | --- |
| ET 工程师查询“2026-08-07 磨机甲的报警次数” | 同步和流式均将对象规范化成 `MXR-77`，范围为 ET，通过 `get_equipment_event_timeline` 调度实际 SQLite 具名查询。查询参数为该机台及当天起止日期，返回 1 条。夹具另放置同日另一机台记录和该机台次日记录，两条均被排除。 |
| WET 工程师发送相同问题 | 两个入口均返回 403。受限来源和模型传输调用数均为 0，响应未附规范机台号或记录。 |
| 经服务端验证的 ET Principal 与仅提交部门请求头的身份 | 前者能按相同机器与日期查询，后者两个入口均拒绝。使用同一工号和租户的未验证请求查看前者的历史会话时，只能读取隐藏受限内容后的只读视图。 |
| 未登记设备、机台参数与文本冲突、同名别名、目录损坏、设备与制程部门冲突 | 要求确认，业务来源和模型调用数为 0。只确认了制程却无法识别问题中的机台时，也不能按整道制程读取数据。 |
| 新产品“蓝晶七号” | Router 给出产品范围 `GaN-R73`，ET 用户可确认登记和查询部门。当前员工良率计划含全厂步骤，未证明可全程按该产品限定，因此只返回澄清。WET 身份在读取前被拒。 |
| CLEAN/WET、EPI/MOCVD、CMP 与未登记别名 | 路由、检索和授权复用规范 ID。单独识别“湿法”这一通用词不足以授权，登记该别名及所属部门后才可用于生产范围。 |
| 查询过程中撤销 WET 支援 | 用真实管理员入口在制程范围解析后撤授权。同步返回 403，流式返回拒绝事件，无结果事件，制程数据提供器与模型调用均为 0。 |
| 已有光刻、Lot 和历史会话 | 保留已登记工作流、光刻必需证据和可选趋势。冻结快照的成员结果为命中 6、未命中 1、未知 1、分母 8。配置独立制造目录后，原所有者和经服务端验证的所有者仍能在同步和流式通过已登记 Skill 读取同一快照。ET/WET 合成报警、撤权归档与恢复有单独回归。 |

[设备与权限用例](../../tests/test_employee_conversation_access.py) · [Lot 快照与已登记 Skill](../../tests/system/test_lot_commonality_api.py)

## 定向复验命令

在仓库根目录，将 `python` 替换为 Windows 的 `.venv-win/Scripts/python.exe` 或 WSL 的 `.venv-linux/bin/python`。项目及工作区 env 文件指向平台空设备，系统用例使用临时实例。下表每行在独立进程运行，避免运行时单例与临时实例互相影响。

```sh
python -B -X utf8 -c "from tests.system.support import isolated_system_environment; isolated_system_environment(); import unittest; unittest.main(module=None)" -v <该组测试模块或方法>
```

| 按组传入的测试名 | 每平台用例数 |
| --- | ---: |
| `tests.test_intent_router`、`tests.test_intent_requests`、`tests.test_intent_runtime_boundaries` | 42 |
| `tests.test_tool_sources_portable`、`tests.test_litho_cpk_portable`、`tests.test_skill_releases_portable`、`tests.test_knowledge_search_portable` | 4 |
| `tests.test_knowledge_search`、`tests.test_knowledge_search_adapters`、`tests.test_knowledge_search_runtime`、`tests.test_retrieval_policy_portable`、`tests.test_factory_search_contract_portable`、`tests.test_personal_knowledge_module_boundaries`、`tests.test_personal_knowledge` | 53 |
| `tests.test_api_chat_boundaries`、`tests.test_manufacturing_module_boundaries`、`tests.test_named_queries_portable` | 23 |
| `tests.test_module_release`、`tests.test_module_release_install`、`tests.test_portable_units`、`tests.test_quality_gate` | 39 |
| `tests.test_default_tool_assembly`、`tests.test_capability_directory`、`tests.test_skill_standard`、`tests.test_skill_agent_assembly`、`tests.test_litho_cpk_skill`、`tests.test_capability_trend_tool`、`tests.test_skill_release_assembly`、`tests.test_default_native_runtime`、`tests.test_duty_answer_evidence` | 82 |
| `tests.test_duty_capability_cards` | 4 |
| `tests.test_employee_conversation_access` | 15 |
| `tests.system.test_lot_commonality_api` | 19 |
| `tests.system.test_lot_commonality_chat` | 4 |
| `tests.system.test_sessions_streaming.SessionsStreamingSystemTests.test_duty_skill_sync_stream_and_revoke_use_actual_dispatch`、`tests.system.test_sessions_streaming.SessionsStreamingSystemTests.test_verified_department_applies_to_tool_skill_retrieval_and_saved_results`、`tests.system.test_sessions_streaming.SessionsStreamingSystemTests.test_legacy_session_history_survives_restart_and_is_read_once_for_new_chat`、`tests.system.test_sessions_streaming.DutyChatRegressionTests.test_register_and_run_a_second_workflow_via_the_duty_catalog`、`tests.system.test_sessions_streaming.DutyChatRegressionTests.test_duty_reg_04_cross_shift_is_not_widened_to_days` | 5 |
| `tests.test_runtime_convergence_acceptance` | 11 |

每个平台共 301 项，WSL 通过 301 项。Windows 通过 300 项、跳过 1 项，失败和错误均为 0。Windows 主机权限不允许测试创建符号链接。相同用例在起点 `50a1934` 上的同一 Windows 环境也跳过，在 WSL 上通过。计数使用每组最外层 unittest 结果，组内再次执行的交付样例没有重复累计。

仓库检查使用 WSL Git。Windows 与 WSL 还分别执行两个边界检查器及默认 Tool 迁移检查。

```sh
python -B scripts/check_repository.py
python -B scripts/check_module_boundaries.py
python -B scripts/check_modularization_boundaries.py
python -B scripts/check_default_tool_migration.py
git diff --check
git diff --cached --check
```

两个边界检查器均通过，MOD-003 受管文件 327 个、错误 0 个。默认具名 Tool 迁移检查通过。Ruff 按本批 Python 文件对比，开发起点 47 条、当前 45 条，按文件、规则、消息对照新增 0 条。

## 仓库外交付

用单独 Git 索引，从开发起点叠加本批文件导出干净源树。两平台均用对应原生解释器，从临时目录构建交付物并在仓库外安装。下方 `<tree>` 是该候选树，`<out>`、`<check>` 分别表示独立的输出和验证目录，同名命令在两个系统上执行。模块包与 `DIFF` 使用同一份应用源码。

```sh
python scripts/build_module_release.py --build-id asset-dir-b2-<tree> --output <out>
python -I <out>/verify_module_release.py --delivery <out> --work-dir <check> --report <report.json>
python -I <out>/verify_module_release.py --delivery <out> --wheelhouse <offline-wheels> --work-dir <wheel-check> --report <wheel-report.json>
python -I <out>/verify_module_release.py --delivery <out> --demo tool_sources --work-dir <tools-check> --report <tools.json>
python -I <out>/verify_module_release.py --delivery <out> --demo skill_release --work-dir <skills-check> --report <skills.json>
python scripts/build_portable_unit.py --output-dir <portable> --verify
```

独立导出树为 `14277f93402e7c89d4aa8057894dc74f308ff971`。两平台均构建 MOD-024 的 5 个分档，交付清单包含 336 个成员。仓库外的 `tool_sources + skill_release` 安装及两个独立演示通过。默认未传 wheelhouse 的验证器将 `model_transport` 记为 NOTRUN，另行传入本地离线 wheelhouse 后两个 Profile 均为 PASS。7 个原可移植 ZIP 均已重建、解包并执行冒烟验证。两个平台还直接比较了起点与交付源码的默认工具清单及三个注册视图的序列化字节。条目数依次为 22、21、1、3，内容相同。

## 开发期间发现的问题与验证范围

- 初版把 PH 作为光刻别名，已有意图回归检出了误识别。现在部门名与制程登记分别处理。个人资料用例中的 `ETCH-07` 也有既有冻结样本，现在将其显式登记到演示目录。
- 离线安装首轮的知识 Tool 尝试读取宿主机的环境，双平台的安装验收阻止了这次调用。已改为向独立验收程序绑定随包目录，保留环境、网络和数据库访问的负向对照。质量门环境断言和 MOD-003 共用文件清单同步更新。默认 Tool 检查中的历史机台也显式绑定到合成目录。
- 本次使用临时 SQLite、文件目录、模拟员工及本机受控的身份适配器。公司 MES、Oracle、真实登录、现场主数据与 Qwen 未接入。浏览器、Live、性能、覆盖率与稳定版完整质量门均未运行。现场仍按 B002 登记。本批的内网交付步骤及回退方法见[手动更新手册](../manual-update-guide.md)。
