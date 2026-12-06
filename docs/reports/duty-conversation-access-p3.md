# P3 值班对话持续授权与恢复

2026-12-06，在原生 Windows 与 WSL 的隔离实例完成本地验收。开发起点为 P2 交接提交 `eec27e99e54ce31035bd64077d654a61e682ff56`，本阶段交付源码为 `73b7efad35d48be526eca6bbf5b751193293afaa`。B002 的累计补丁和部署步骤见[内网更新记录](../manual-update-guide.md#更新记录)。用例对应[方案第 3 节和 P3 通过条件](../duty-access-control-plan.md#p3-对话持续授权与恢复)。

## 工程师可观察到的行为

| 场景 | 已验证的结果 |
| --- | --- |
| ET 工程师 MOCK006 同时支援 WET，新建对话询问昨晚的设备报警 | 返回可选范围 ET、WET，业务查询次数为零。选 ET 只返回 ET-A1，选 WET 只返回 WET-B1 和 WET-B2。追问同批明细沿用已确认范围。明确比较时，返回两组记录、各自来源和同一统计时间窗。 |
| 两个部门的 Skill 都叫「设备异常排查」 | 手动请求绑定稳定标识与版本。两个流程均适用时先返回候选。版本过期或必需 Tool 被停用时，查询次数为零。机台与部门不符、部门未授权、比较中有一侧无法限制查询范围，分别得到明确拒绝。 |
| 授权到期或管理员主动撤销 | 同一人只查过 ET 的对话仍能发送。实际使用过 WET 的整条对话转为只读；ET 历史仍可读，WET 问答保留位置和时间，正文、附件及引用以占位代替。搜索受限字符串无命中，受限运行审计和附件直链无法读取。 |
| 旧窗口继续发送，同步或流式接口重试原请求 | 服务端拒绝，拒绝前后的消息数、运行数一致；业务来源与模型均未调用。已在运行的比较若在第一组取数时被撤权，第二组没有查询，流中没有受限正文、最终结果或成功记录。提交回答的临界点发生到期时，同一数据库事务回退回答与成功记录。 |
| 缺少 WET 支援且原 Tool 已停用 | 仅恢复支援时保持只读。恢复全部必需权限后，原登录、原对话可继续追问。浏览器用同一个实例目录实际重启服务，复查归档状态，重新授予支援后仍能在同一对话看到原结果、发送新消息。 |
| 回读结果与使用旧数据 | 快照翻页、分析附件及引用它的派生回答都复核原权限和对象归属。可从旧执行回执确定部门的对话可恢复；缺乏依据或元数据损坏的旧记录保留并遮蔽。新建对话不继承受限消息，客户端传入的历史记录不能进入员工模式的模型请求。 |

权限判定使用服务器持久记录的实际依赖。单纯浏览目录、收到候选或执行前已被拒绝，不会因支援到期锁住整段历史。已知支援截止时刻、回到页面和发送后都会刷新权限。此前已显示在设备上的内容无法追溯收回。

## 实现与数据

- [对话授权规则](../../app/bootstrap/conversation_access.py)和[消息存储](../../app/conversation/sessions.py)在现有 JSON 元数据中写入版本化授权依据。整条对话判断覆盖全部历史，即使某条消息已超出模型上下文也要检查。模型只接收服务端重新筛选后的消息和本次范围可用的工具。
- [查询范围装配](../../app/bootstrap/department_chat.py)先核对部门与业务对象，再调用具名报警 Tool。ET、WET 的合成源按部门取数，「昨晚」采用 UTC+8 最近已结束的 20:00 至次日 08:00。两份同名 Skill 的清单和说明随应用制品交付。不能按部门限制的真实来源仍需在接入时补其查询能力。
- [聊天服务](../../app/api/services/chat.py)、[流式服务](../../app/api/services/chat_stream.py)、[结果读取](../../app/bootstrap/result_access_assembly.py)和[前端会话控制器](../../frontend/static/app/sessions/controller.js)分别负责执行、交付、回读与页面状态。回读仍受租户、所有者、会话生命周期和读取预算约束。缺少可核实部门范围的旧 Lot 分析不能作为员工聊天附件。
- P3 沿用 P1/P2 的登录模式、实例和数据库结构，通过现有消息与结果元数据保存授权依据。Python、Node/npm 和离线依赖包无变动。

## 定向验收

Windows 使用 `.venv-win/Scripts/python.exe`（3.13.5）和 Node 22.17.1，WSL 使用 `.venv-linux/bin/python`（3.11.15）和 Node 22.22.2。以下命令中 `python` 取对应平台解释器；Chromium 测试让该解释器所在目录在 PATH 首位。测试使用临时数据库、随机本地模拟密码、回环服务和隔离配置。

```text
python -m unittest -v tests.test_employee_conversation_access tests.test_employee_permissions tests.test_employee_login tests.test_result_access_runtime tests.test_tool_result_store tests.test_analysis_attachment tests.system.test_lot_commonality_chat tests.system.test_sessions_streaming.DutyChatRegressionTests tests.test_capability_directory tests.test_skill_standard tests.test_module_release
node --test tests/app_sessions_chat.test.js
node node_modules/@playwright/test/cli.js test tests/e2e/employee-login.spec.js -g "P3 |personal administrator" --reporter=list
python scripts/check_repository.py
python scripts/check_module_boundaries.py
python scripts/check_modularization_boundaries.py
git diff --check
```

| 检查 | Windows | WSL |
| --- | --- | --- |
| Python，含 7 项 P3 的 HTTP、存储与模型请求用例 | 119 项中 118 通过。现有符号链接拒绝用例因测试账号无法创建链接跳过 1 项 | 119/119 通过，含符号链接拒绝 |
| Node 聊天和会话控制器 | 6/6 通过 | 6/6 通过 |
| Chromium，仍打开的页面、撤销、实际到期、重启、重新授权及个人管理员回归 | 3/3 通过 | 3/3 通过 |
| 从固定源码导出运行树，离开仓库以 `run.py --source-mode worktree` 启动，使用真实本地 HTTP 完成撤权、遮蔽、拒绝和恢复 | 通过 | 通过 |

模块边界检查通过，受管源码 324 个、错误 0。源码制品测试还核对全部 332 个成员的归属及两份新 Skill 的四个文件位于预期 ZIP，内容与源文件逐字节一致。内网累计文件包属于另一种交付口径，导出方法和仓库外启动结果见[手动更新手册](../manual-update-guide.md#更新记录)。

初版隔离实例缺少模型目录种子，快照夹具使用了契约外的字段；改用正式初始化入口和既有快照契约后复验。一次范围拒绝在写入消息后才发生，现已在持久化前校验并验证拒绝不会泄露机台或增加归档对话记录。交付测试原先固定断言 318 个成员，在 P2 源码上核对得到 321 个受管文件和 4 个 Skill 资源，本次另增加 3 个受管文件和 4 个资源。浏览器早期出现相邻测试端口冲突，以及撤权恰逢上一轮页面刷新导致按钮已隐藏的超时。双平台使用独立端口对；旧窗口用例先打开已保存的对话，再撤权发送。到期用例独立使用另一个工号，保留原超时设置。

另一次 Windows 回归出现 3 个错误、2 个失败，集中在既有 Lot 对话与综合用例。同一回环模型夹具在系统代理设置下收到 0 次请求，显式直连回环后收到预期的 2 次，返回完整分析引用。已在系统测试的隔离环境中为回环地址加入代理例外，保留现有例外；应用的模型、代理与凭据配置沿用现场设置。

本阶段使用 SQLite 和合成部门数据。公司认证、Oracle、MES、公司 Qwen、真实 PostgreSQL 部署、生产负载及现场安装仍待相应环境验证。稳定候选完整质量门未运行。下一阶段 P4 负责 Tool/Skill 卡片、按部门预览、注册和 MD/ZIP 导入。
