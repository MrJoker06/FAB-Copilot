# 值班聊天历史清理第三、第四批验收

开发分支 `feat/pe-ee-duty-workspace`，工作树 HEAD 为 `7173e6f`。以下标识是可重建的 Git 树。现场登记基线仍为 B002。

| 阶段 | 起点 → 目标 | 可观察的变更 |
| --- | --- | --- |
| 第三批 | `2cf7b99` → `7b64e2a16782cb7617d99fc227c49518768ba299` | 业务能力维护 Cpk、报警计数和原因分布的追问及结果格式。Cpk 读数与引用核对共用规则。有限报警样本保留范围限制。新计划拒绝历史 SQL 步骤；历史读取与显式回放保留。此前完成的概念分流和 Lot 附件准备沿用。 |
| 第四批 | `7b64e2a` → `e41250a18c23b2ae15c9fe02cae4e4bc638dd960` | 开班页、附带检查项的聊天和历史引用经同一服务端来源按身份与班次读取。页面保留工程师输入的追问。无来源时返回不可用。「你能做什么」按本轮获准能力回答。无模型且无可执行计划时结束并说明零查询。 |

## 运行前后对照

在隔离配置下，“查询这些 lot 的共同点”原先无业务调用，答复却提及工厂汇总。企业数据规模或总览请求在无模型且无计划时还会尝试总览与设备工具。当前同步与流式入口对这三种输入均返回空的工具轨迹，Dispatcher 调用数为零，答复说明未执行新的业务查询。已有受控计划仍走原执行与权限复核路径。

以单条默认 system 提示和同一条 Lot 问句按当前文本估算器计算，system 提示从 1969 字符变为 1789 字符，两条消息合计估算从 1581 变为 1473 tokens。这一对照未包含工具定义或会话历史，也未取得服务端 usage。检查班次按原引用读取；上一班、越权岗位、来源下线以及页面、聊天、历史一致性通过实际 HTTP 入口核对。

## 复验

Windows 使用 `.venv-win/Scripts/python`，WSL 使用 `.venv-linux/bin/python`。以下参数在两个环境相同，使用合成来源。

```bash
python -m unittest tests.test_trace_replay tests.test_default_native_runtime tests.test_duty_answer_evidence tests.test_domain_playbooks tests.test_playbook_evaluation tests.test_turn_decision tests.test_runtime_dependency_types tests.system.test_sessions_streaming.DutyChatRegressionTests tests.system.test_sessions_streaming.SessionsStreamingSystemTests.test_checklist_source_is_shared_by_page_chat_and_history tests.system.test_sessions_streaming.SessionsStreamingSystemTests.test_no_model_no_plan_never_dispatches_overview_and_capabilities_follow_grants tests.system.test_sessions_streaming.SessionsStreamingSystemTests.test_duty_checklist_chat_rechecks_role_and_uses_the_exact_previous_shift
```

同组 79 项。Windows 浏览器另验开班检查一例。Windows 测试输出含 SQLite 连接回收警告及 TestClient 弃用提示。开发中已同步依赖端口计数和源码边界台账；旧断言与清理后的端口数量不符。

从第四批候选树导出源码，在两个平台各用 `scripts/build_module_release.py --output <delivery> --build-id duty-cleanup` 构建 5 个归档、343 个成员。分别用 `scripts/verify_module_release.py --delivery <delivery> --work-dir <仓库外新目录> --report <report> --wheelhouse <离线轮子目录>` 安装并执行。两平台的 `tool_sources+skill_release` 均通过 44 项工具样例与两种 Cpk 模式，`model_transport` 均通过，网络调用为零。原始结果在本地 `runtime/quality/duty-cleanup/verify-win.json` 和 `verify-wsl.json`。

累计 DIFF 含 137 个交付文件，新增 30、修改 107。用独立临时 Git 索引对两批局部补丁及 B002 累计补丁分别正、反向重放，核对完整目标树与起点树。两批局部补丁在本地 `runtime/quality/duty-cleanup/{third,fourth}.patch`。先前 DIFF 中的空白上下文行带单个空格，影响仓库文本检查；重新生成时使用 Git 的 `diff.suppressBlankEmpty`，并复验重放。现场安装与回退见[手动更新手册](../manual-update-guide.md)。

本轮覆盖离线行为。企业正式开班数据源、真实 MES、真实模型和稳定版本完整质量门均未验收。现场尚需指定已安装的可信来源，验证实际授权与班次字段。
