# FAB-P0-1 指标与展示验收

**2026-12-12 · 本地离线通过**　[任务与验收条件](../fab-duty-data-architecture-plan.md#fab-p0-1-指标与展示) · [阶段台账](../todos/enterprise-data.md#值班数据与工程分析) · [更新与回退](../manual-update-guide.md#2026-12-12--fab-p0-1-指标与展示)

完成 a、b、c。E1 同周同设备的普通能力和可选趋势均为 10 组。E2 由设备状态区间算出加工占比 5.21%，报警事件及其时长单列。12 月 12 日附加检查的两项失败见第 4 节，12 月 14 日已修正并复验，见第 5 节。尚未进行现场验收。

## 1. 对照范围

- 分支 `feat/pe-ee-duty-workspace`，开发 HEAD `7173e6f3a5f39eaf48246c7c6caf8f5ed16ce2be`。实施前已有 GaN、运行时、界面、测试及文档等未提交变更，单独从 HEAD 检出无法复现本次基线。
- 从前一交付候选树 `91a3eec9f5deb85437640123c02892af6d19623b` 选入 20 个应用路径、3 个前端路径、5 个边界及发布清单，形成 Git 树 `76a1fff2f0991acf64f37255e352f0d1d54a6353`。测试和开发文档另存。工作树中 `frontend/static/app/bootstrap.js` 和 `frontend/static/app/layout/controller.js` 的其他改动未选入，独立导出候选前端复验。
- 输入为独立生成的 `gan-duty-v2` 30 天合成样本，结束日 2026-12-11，按 UTC+8 的场景时钟读取。使用隔离的 demo 分析员和本地员工会话。所有数字只证明样本上的计算和显示。改造前数值取自[起点观测 E1、E2](../fab-duty-data-architecture-plan.md#2-改造起点和复核口径)。
- 沿用环境和模型设置。无新增依赖、表、环境变量或迁移。内网固定基线 B002 未推进。[累计 DIFF](../../DIFF) 包含 182 个路径，新增 39、修改 143。用独立 Git 临时索引从 B002 正向重放得到候选树，反向重放恢复 B002 的完整树。未在公司环境安装或回滚。

## 2. FAB-P0-1a、b　制程能力、展示和聊天

**问题。** 2026-11-30 至 12-06，LITHO-02 原普通查询有 10 组，可选趋势将 70 次过站的均值、5 种指标和两种单位合成一行 Cpk 0.50。相同周和设备的不同配方还会被视为重复。另发现聊天准备查询时机台筛选未传到底层。

**处理。** [普通查询与报表](../../app/tools/process_diagnostics/data_source.py)和[可选周趋势](../../app/tools/capability_trend/sqlite_source.py)复用有效样本选择，按量测时点和可比组计算。组键保留工序、设备、项目、单位、规格、粒度及有依据的产品、层、含版本配方。旧过站来源保持其原有粒度。保留机台筛选，趋势按完整组检查重复。光刻必需证据未放松，趋势仍可选。聊天按组核对数值，页面同时给出配方、规格、量测、单位和样本，不以统一阈值判定工艺稳定。

**独立核算。** 直接读取合成库 `gan_measurements`，通过 `run_id` 关联 `process_runs`，限定 `LITHO-02` 及量测时间区间 [2026-11-30, 2026-12-07)。这组样本中配方、单位及上下限足以分出 10 组。每组用原值与 `statistics.pstdev` 单独计算总体标准差，再取均值离两侧规格的较小距离除以三倍标准差。展示值四舍五入，计算使用未舍入值。普通、周趋势及直接报表逐组一致，实际聊天 Tool 的行与普通查询一致。

| Recipe | 量测 | 单位 | 规格 | 量测数 | 均值 | 总体标准差 | Cpk |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: |
| GAN-HEMT-H.GATE.LITHO.v1 | Gate CD | nm | 772～828 | 4 | 801.924 | 6.301 | 1.38 |
| GAN-HEMT-H.MESA.LITHO.v1 | Resist CD | nm | 1047.5～1137.5 | 6 | 1101.655 | 27.823 | 0.43 |
| GAN-HEMT-H.OHMIC.LITHO.v1 | Contact CD | nm | 1320～1440 | 8 | 1373.927 | 8.214 | 2.19 |
| GAN-HEMT-H.OPEN.LITHO.v1 | Opening CD | nm | 816～886 | 7 | 847.352 | 7.131 | 1.47 |
| GAN-HEMT-H.PAD.LITHO.v1 | Pad opening | um | 60.25～66.25 | 6 | 62.496 | 0.168 | 4.46 |
| GAN-HEMT-S.GATE.LITHO.v1 | Gate CD | nm | 472～528 | 4 | 499.896 | 3.239 | 2.87 |
| GAN-HEMT-S.MESA.LITHO.v1 | Resist CD | nm | 905～995 | 11 | 955.679 | 24.907 | 0.53 |
| GAN-HEMT-S.OHMIC.LITHO.v1 | Contact CD | nm | 1140～1260 | 8 | 1194.734 | 9.545 | 1.91 |
| GAN-HEMT-S.OPEN.LITHO.v1 | Opening CD | nm | 705～775 | 8 | 741.051 | 6.146 | 1.84 |
| GAN-HEMT-S.PAD.LITHO.v1 | Pad opening | um | 52～58 | 8 | 55.180 | 0.554 | 1.70 |

- [样本对账](../../tests/test_gan_duty_data.py)与[趋势用例](../../tests/test_capability_trend_tool.py)覆盖分组及边界。另用 9、11、9、11 和规格 7～13 验算均值 10、总体标准差 1、Cpk 1.00。单边规格只用存在的一侧，零方差不报 Cpk。错绑两种配方的数值须被拒绝，避免将 R1 误认成 R10。小样本不据此给出生产能力等级。
- [聊天入口](../../tests/system/test_duty_cpk_consistency.py)用新会话分别访问 `/api/chat` 和 `/api/chat/stream`，核对 `get_process_capability` 的返回行及回看轨迹。[员工权限](../../tests/test_employee_conversation_access.py)输入「查询 2026-11-30 至 2026-12-06 LITHO-02 的 Cpk 是多少」。无 PH 权限两端均 403，临时支援期间两端各查一次指定机台，各得 10 行。答复含 H.MESA 配方、LSL 1047.5 nm 和 Cpk 0.43，历史内容一致。模拟时钟推进到授权截止时刻，原会话只读，两个入口均 403，不含受限配方。拒绝阶段数据读取为零，未请求外部模型。
- [浏览器](../../tests/e2e/duty-metrics.spec.js)从日期筛选进入制程能力并切换 LITHO，全表逐行比对 HTTP 返回。1440 和 390 像素下均可读，空数组和模拟 503 均清除旧值并区别提示。

## 3. FAB-P0-1c　设备事件、状态与生产率

[区间计算](../../app/tools/equipment_health/state_intervals.py)按整机或各腔分别与查询窗口求交，采用左闭右开，同状态重叠只计一次。缺口或未知状态标为部分覆盖，互斥重叠标为冲突，不给出整窗占比。即使有已观测的分段统计也不补造完整停机时间。只提供事件时，停机未知。仅有腔室数据时显示「仅腔级数据」，不据腔分钟推断整机停机。

| ETCH-07 查询 | 原问题 | 本次实得及核算 |
| --- | --- | --- |
| 2026-12-09 全天 | 按开始时点选整段，得到 4,254 分钟、3.53% | 双腔合计 2,880 腔分钟，含加工 150、计划停机 120、待机 2,610。加工占比 150 ÷ 2,880 = 5.21%。计划停机两腔各 60 分钟 |
| 2026-12-05 至 12-08 | 报警时长被当成停机 | 报警 12 次共 36 分钟，独立状态记录显示停机 0 腔分钟 |
| 缺状态区间、存在报警 | 容易把事件分钟当停机或填零 | 浏览器注入 2 次事件、35 分钟且无状态，显示「未知 · 状态缺失」 |

健康与生产率直读、Ready 和 Loop 的 Tool 结果逐行相等且有来源。另用[人工区间](../../tests/test_equipment_state_intervals.py)检验跨日裁剪、首尾相接、重复、并行、缺口及冲突。覆盖只针对已观测通道。没有权威腔室清单时，整窗完全没有出现的腔室无法据此确认。下一阶段需单独检查来源覆盖。

## 4. 复核方式与限制

| 验收 | Windows | WSL Ubuntu 24.04 |
| --- | --- | --- |
| 定向 Python，41 个模块 | 284 通过，103.164 秒 | 284 通过，72.924 秒 |
| 另跑真实应用聊天入口，隔离模型 | 1 通过，1.234 秒 | 1 通过，1.294 秒 |
| MOD-024 重建后仓库外验证 | tool_sources、skill_release 均 PASS | tool_sources、skill_release 均 PASS |
| Playwright 3 个用例 | 工作树和独立候选前端各 3/3 | 未重复执行浏览器 |
| 仓库、模块、模块化边界 | 未重复执行 | 均通过，339 个受管文件，0 个边界错误 |

**2026-12-12 附加检查的两项失败。** 使用当前测试与上一候选 `91a3eec` 导出的应用及前端在 WSL 独立复现，保留原测试和失败记录。

1. `tests.system.test_lot_commonality_chat` 两端各 3/4。`test_attached_reference_is_reauthorized_and_read_by_reference` 返回 500。记录显示本地协议夹具 `scripts/local_openai_protocol_fixture.py` 访问空的 `summary["candidates"][0]` 抛出 IndexError。真实上游行为未验证。Lot API 用例另在定向集合内通过，不能据此认定全部 Lot 聊天通过。
2. `node --test tests/app_controllers.test.js` 通过 4/5。模型设置控制器的 Thinking 参数断言失败，制造总览用例通过。本阶段没有改动模型控制器。

**过程记录。** 初跑设备健康等价测试有 9 个错误，测试未建立存储绑定，已改为隔离注入。开发中另暴露部分窗口误报、旧表与挂载库路径兼容、切片缺件和兼容依赖台账问题，修正后复跑。仅 14 天数据不能证明 90 天完整覆盖，分别检查 14 天完整与长窗口部分覆盖。早期并行运行见日志轮换和资源告警，最终用独立临时目录和分组运行。上述结果限本地定向范围，未运行完整质量门、远程 CI、真实模型、MES 或公司数据库。

**命令与证据。** Windows 用 `.venv-win/Scripts/python.exe`，WSL 用 `.venv-linux/bin/python`。下列命令中 `python` 指对应解释器，`Q` 指 `runtime/quality/fab-p0-1`。本机辅助脚本、日志与截图留在忽略目录。`unit.py` 将日志和实例指向临时目录，屏蔽项目和工作区环境文件，调用 `tests.system.support.isolated_system_environment()` 后用 unittest 加载以下模块。重新搭建时可在同等隔离环境用 `python -m unittest` 运行相同清单。

```bash
Q=runtime/quality/fab-p0-1
python -B -X utf8 "$Q/unit.py" \
  tests.test_capability_trend_tool tests.test_process_diagnostics tests.test_process_diagnostics_adapters \
  tests.test_gan_duty_data tests.test_process_diagnostics_runtime tests.test_duty_answer_evidence \
  tests.test_evidence_validator tests.test_evidence_serialization tests.test_answer_synthesizer \
  tests.system.test_data_reports tests.test_diagnostics_sqlite_functions tests.test_litho_cpk_skill \
  tests.test_gan_shift_scenarios tests.system.test_gan_shift_api tests.test_employee_conversation_access \
  tests.test_employee_permissions tests.system.test_lot_commonality_api tests.test_equipment_health_tool \
  tests.test_equipment_health_dispatch tests.test_equipment_health_equivalence tests.test_equipment_health_lifecycle \
  tests.test_equipment_state_intervals tests.test_operational_reports tests.test_operational_reports_adapters \
  tests.test_operational_reports_runtime tests.test_tool_sources_runtime tests.test_equipment_health_portable \
  tests.test_tool_sources_portable tests.test_agent_assembly_portable tests.test_enterprise_tools_portable \
  tests.test_knowledge_search_portable tests.test_loop_dispatcher_portable tests.test_named_queries_portable \
  tests.test_operational_reports_portable tests.test_process_diagnostics_portable tests.test_production_reports_portable \
  tests.test_ready_dispatcher_portable tests.test_runtime_ports_portable tests.test_litho_cpk_portable \
  tests.test_tool_sources tests.test_evidence_policy_v2
python -B -X utf8 "$Q/unit.py" tests.system.test_duty_cpk_consistency
python -B -X utf8 "$Q/unit.py" tests.system.test_lot_commonality_chat
node --test tests/app_controllers.test.js
node node_modules/@playwright/test/cli.js test --config "$Q/pw.cjs" duty-metrics.spec.js
node node_modules/@playwright/test/cli.js test --config "$Q/pw-candidate.cjs" duty-metrics.spec.js
python -B "$Q/pack.py"
python scripts/check_repository.py
python scripts/check_module_boundaries.py
python scripts/check_modularization_boundaries.py
git diff --check
```

- `pack.py` 调用 `scripts/build_module_release.py --output <交付目录> --build-id fab-p0-1`，切换到仓库外临时目录，分别用 `python -I <交付目录>/verify_module_release.py --delivery <交付目录> --work-dir <临时目录>/work --report <报告> --demo <名称>` 执行两个 Profile。更新 MOD-005、007、009、024 的成员约束以及 MOD-003 的文件归属，含前一候选已有 GaN 文件的登记缺口。
- 原始证据包括 `final-{win,linux}.txt`、`chat-entry-{win,linux}.txt`、`isolot-{win,linux}.txt`、`old-replay.txt`、`pack-final-{win,linux}.txt` 和 `check_*-accepted.txt`。独立候选截图位于 `candidate-browser/` 下的 `cpk-1440.png`、`cpk-390.png` 与 `equipment.png`。数据来自本地回环服务，故障和缺状态分支经浏览器拦截注入。
- 下项为 FAB-P0-2a，需核对来源实际覆盖，尤其是有记录、覆盖内零条及尚未覆盖。保留本阶段 E1、E2 对照。

## 5. 2026-12-14 同步前复验

开发分支 `feat/pe-ee-duty-workspace`。保留远端 `a8d3a12` 的四个在先提交。本次源码提交 `b346227213c51e9023be6285a3afc0023e6eeef7`，从 B002 正向重放累计补丁得到 `a3963b35f72996bc3bd1d1ba42baca1e08d7d805`，反向恢复 B002。12 月 12 日的 `76a1fff` 是指标验收时的历史候选。

| 初次观察 | 修正及复验 |
| --- | --- |
| 154 项补充测试中，同一制程遍历用例的「晶圆电测」「wafer probe」两个子用例均误入设备故障 | 已识别制程名称从意图打分文本中排除，原问题继续用于范围、日期、风险和授权。两种问法均为 CP 综合诊断。补测明确报警、追踪和概念解释 |
| 直接进入报表时，旧单测仍期待总览查询 | 保留按需加载行为，核对直接进入报表、资料、共性分析时零总览请求。切到总览才发请求，重复点击共享进行中的请求 |
| 旧模型控制器测试缺少默认档位接口 | 测试补全接口，旧值为低，切换模型后按该模型声明选中，仍验证原保存报文和成功提示。未改用户配置 |
| Lot 测试使用旧版固定批号，GaN 样本下空候选引发夹具异常 | 从隔离快照选取 3 个实际存在的批号，回环夹具识别两种合成编号。新增候选非空断言，保留按引用读取成员的断言。两端各 4/4 通过 |
| 首次合并浏览器检查 7 通过、2 失败、1 未运行。询问依据触发澄清，后续测试工作进程重复注册测试模型返回 409 | 分析任务中的「依据是什么」不再单独触发概念解释。真正同时要求解释和查数仍澄清。修正后在新的隔离服务上全组重跑 10/10，含失效引用和其他用户读取被拒绝 |
| 扩展至 213 项时，Skill 切片仍按 117 个文件验收 | 对照上游清单，新增 `app/core/cpk_readings.py`，明确检查该模块及 118 个文件。隔离环境下 Ready 和 Loop 均通过 |

Windows 与 WSL 在独立测试库各跑 213 项及独立 4 项 Lot 聊天，合计每端 217 项通过。Windows 有 Starlette 测试客户端弃用提示。一次沙箱内单独运行的路由测试卡住，已结束该进程。相同模块通过两端隔离回归。Windows Node 26/26、Chromium 10/10。WSL 仓库检查通过，339 个受管文件，0 个边界错误。各平台重建交付物后，从仓库外验证 `tool_sources`、`skill_release`、`model_transport` 均 PASS。只使用本机离线依赖、合成样本及回环模型夹具。未运行 full、真实模型或现场联调，远程 CI 结果另计。

下列命令中 `Q=runtime/quality/fab-sync-1214`，`unit.py` 与 `pack.py` 的隔离方式同第 4 节，模型传输使用现有离线 wheelhouse。Playwright 设置 `FAB_TEST_GAN_WEEK=1` 并选择空闲回环端口。原始输出保存在本地 `Q` 下的 `final*.txt`、`lotfinal*.txt`、`node-final.txt`、`lot-ui-fixed.txt`、`check.txt`、`pack-*.txt` 及各 Profile 报告。

```bash
python -B -X utf8 "$Q/unit.py" tests.test_model_api_formats tests.test_chat_context_window tests.test_gan_duty_data tests.test_gan_shift_scenarios tests.system.test_gan_shift_api tests.test_equipment_state_intervals tests.test_capability_trend_tool tests.system.test_duty_cpk_consistency tests.test_employee_conversation_access tests.test_employee_permissions tests.test_employee_login tests.system.test_model_governance tests.test_intent_router tests.test_duty_answer_evidence tests.system.test_data_reports tests.test_intent_requests tests.test_intent_runtime_boundaries tests.test_knowledge_search tests.test_lot_commonality_contract tests.system.test_lot_commonality_api tests.test_litho_cpk_skill tests.test_tool_sources_portable tests.test_litho_cpk_portable tests.test_knowledge_search_portable tests.test_skill_releases_portable
python -B -X utf8 "$Q/unit.py" tests.system.test_lot_commonality_chat
node --test tests/context_usage_breakdown.test.js tests/thinking_control.test.js tests/app_layout_bootstrap.test.js tests/model_capabilities.test.js tests/admin_model_governance.test.js tests/app_controllers.test.js
node node_modules/@playwright/test/cli.js test lot-commonality-chat.spec.js lot-commonality.spec.js duty-metrics.spec.js --grep 'deep link to|制程能力|制造总览|E2E-LCA-CHAT'
python -B "$Q/pack.py"
python -B scripts/check_repository.py
```
