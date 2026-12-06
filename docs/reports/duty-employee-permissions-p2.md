# P2 个人管理员、管辖部门与业务支援验收

2026-12-06，`feat/pe-ee-duty-workspace`，开发起点 `1a7d8529395c690a697ee49b02a9927769586232`。已通过原生 Windows 和 WSL 的本地模拟验收。[阶段要求](../duty-access-control-plan.md#p2-管理分权与支援) · [源码版本和现场更新](../manual-update-guide.md#更新记录)

## 本机试用

1. 使用 [P1 双平台启动步骤](duty-employee-login-p1.md#本机试用)建立独立本机实例。在启动进程前，PowerShell 设置 `$env:FAB_INITIAL_SUPER_ADMIN_ID_NO = 'MOCK001'`，WSL 设置 `export FAB_INITIAL_SUPER_ADMIN_ID_NO=MOCK001`。部署配置默认留空。
2. 用 MOCK001 登录，从「我的权限 → 进入管理后台 → 人员与权限」查询 MOCK003，选择「普通管理员」。首次任命默认勾选七个开放部门，保存后可缩至 WET 或清空。超级管理员能看到管理角色的近期变更人、时间和前后范围。
3. 在另一浏览器会话用 MOCK003 登录，查询主部门为 ET 的 MOCK006，在 WET 范围内授予支援。可以立即生效或指定开始时间，截止可留空。重叠的不同支援时段会提示冲突。选错工号时先重新查询，再提交。
4. 用 MOCK006 打开「我的权限」，查看主部门、有效及将生效的支援和最近 20 笔失效支援。打开窗口时按服务端时间安排下一次到期刷新，重新聚焦也会刷新。撤销后重新打开即可看到撤销人和时间。若要在目录中验证可见性，先在「工具与技能」将 `get_capability_trend` 与 `litho-cpk-diagnostic` 的归属设为 WET。

## 实现与验收依据

| 场景 | 已验证的结果 |
| --- | --- |
| 个人管理员与降权 | 先验证账密并匹配开放主部门，再按显式工号初始化首位 Super Admin。每次受保护请求从实例运行库读取当前角色与支援。普通 Admin 的默认七部门按名单保存，缩至 WET、清空、撤任在原登录会话的下一次请求生效。调整初始化变量不能重复提权。已验证先任命第二位 Super Admin 再撤换首位，平台保留最后一名 Super Admin。[个人授权存储](../../app/persistence/employee_access.py) |
| 管辖与业务分开 | 受管部门只用于后台管理。普通员工不能写管理接口，普通管理员不能任命管理员或管理全局模型、运行配置和监控。共享令牌、客户端工号及角色头无法绕过个人管理范围。支援成员的 Tool/Skill 采用主部门加有效支援部门，报表、资料与 RAG 继续消费自身的业务授权。[身份边界](../../app/api/employee_login.py) · [能力目录](../../app/bootstrap/capability_catalog.py) |
| 资源的变更前后范围 | 在 Tool/Skill、报表文件夹与共享资料区上分别检查原规则与拟议规则，包括删除开放部门、改为通用、停用及搬移。通用资源影响七个开放部门。报表保存会合并当前管理员看不到的原有项，并检查祖先和下属条目。较大管辖范围中打开的旧页面重提越权内容时收到 403。资料文件直链、重试和目录预览也受相应检查。[报表目录](../../app/api/report_directory.py) · [共享资料](../../app/knowledge/shared_documents.py) |
| 工号与支援的生命周期 | 同一时间段四个并发请求得到同一个 grant_id，数据库有一笔授予。同部门相互重叠的不同授权拒绝，开始时刻生效、截止时刻失效。重放撤销只记录一次。MOCK006 获得 WET 两项能力后主部门仍为 ET，MOCK005 的能力目录未变。受限 WET 报表、SOP 文件、RAG 候选与引用详情均未向支援工程师开放。[HTTP 与真实存储用例](../../tests/test_employee_permissions.py) |
| 审计与数据归属 | 角色、支援、撤销在应用 SQLite 与个人审计同一事务提交，按租户、对象工号、操作者、时间及前后状态追溯。自然到期由已登记的截止时间判定。能力注册和共享资料权限的审计与资源写在各自 SQLite 事务中。报表权限审计随目录 JSON 原子替换，公共和后台 API 只返回对应目录内容。人员源只读，模拟账号验证和人员数据各自独立。 |

## 双平台定向验证

| 核对项目 | Windows | WSL |
| --- | ---: | ---: |
| Python 定向模块，含本阶段 6 个新增真实 HTTP/存储用例 | 74/74 | 74/74 |
| 受信身份的工具、技能、检索和历史结果，以及越权拒绝早于业务来源的系统用例 | 2/2 | 2/2 |
| 管理前端、API 客户端及工作台装配的 Node 用例 | 18/18 | 18/18 |
| Chromium，三人管理、七部门员工登录、既有独立管理端、技能目录、报表和资料 | 15/15 | 15/15 |

Windows 使用 Python 3.13.5、Node 22.17.1；WSL 使用 Python 3.11.15、Node 22.22.2。选择对应平台的虚拟环境后，在根目录执行下列命令；浏览器进程所用的 `python` 也须指向该环境。

```text
python -m unittest tests.test_employee_permissions tests.test_employee_login tests.test_identity_boundary tests.test_identity_contract_portable tests.test_api_router_boundaries tests.test_version_contract tests.test_display_materials tests.test_audit_policy tests.test_capability_directory tests.test_runtime_storage_separation tests.test_factory_search_backend_boundary
python -m unittest tests.system.test_sessions_streaming.SessionsStreamingSystemTests.test_verified_department_applies_to_tool_skill_retrieval_and_saved_results tests.system.test_sessions_streaming.DutyChatRegressionTests.test_duty_reg_06_departments_enforce_tool_deny_before_source
node --test tests/admin_model_governance.test.js tests/app_core.test.js tests/app_layout_bootstrap.test.js
node node_modules/@playwright/test/cli.js test tests/e2e/employee-login.spec.js tests/e2e/duty-management.spec.js tests/e2e/admin-governance.spec.js
python scripts/check_repository.py
git diff --check
```

WSL 首轮三人浏览器用例超过 30 秒。工程师和普通管理员的测试准备改用真实登录 API 建立各自 Cookie，保留超级管理员表单登录和三个独立浏览器的实际授权操作。后续扩展集曾两次出现 14/15，暴露出两个可复现的就绪问题。能力目录请求进行中可点击「注册」，导致表单未打开。工作台首屏显示「我的权限」时，按钮也可能先于其事件处理器可用。两处按钮现在分别在目录读取成功、点击事件绑定后启用。浏览器回归有意延迟真实目录请求和权限脚本，分别核对等待状态及后续实际操作，沿用原有 30 秒单例超时。Windows Python 仍输出既有 Starlette TestClient 弃用提示。

两处修复后的最终浏览器结果为 Windows 15/15、WSL 15/15。WSL 仓库静态检查和两套模块边界检查通过，MOD-003 核对 321 个源码文件、0 项错误。

本次使用模拟人员表和独立本地运行库。完整稳定版本质量门、真实模型、公司账号认证和 Oracle 均未运行。P3 继续处理查询部门与对话持续授权，P4 负责卡片与导入装配，P5 负责现场联调。

## 2026-12-06 · 全公司范围内的实名超级管理员

任命对象由全公司人员表中的唯一工号和有效主部门确定。新租户使用 `FAB_INITIAL_SUPER_ADMIN_ID_NO` 指定首位负责人。通过本人账密验证和人员查询后，首次任命和审计在同一笔事务中写入。已有超级管理员的租户由实名负责人在「人员与权限」任命和交接。沿用现有运行库与账号，管理 Key 在员工模式下没有任命入口。

本机样例中，MFG 的 `MOCK014` 可以被指定为首位，也可以由现任负责人任命。其工作台与权限页显示真实主部门 MFG，管理范围列出七个开放业务部门。默认能力目录展示通用项，按部门查询时可以明确选择开放部门。MFG 的另一员工 `MOCK017` 保持业务准入限制。实名任命也验证了另一个非业务部门 IT 的 `MOCK018`。现任负责人能完成交接，撤任者下一次请求被拒，最后一位超级管理员受保护。

| 定向验收 | Windows 原生 | Linux/WSL |
| --- | --- | --- |
| 工号登录、个人管理员、持续授权、能力卡片与目录的 Python 用例 | 34/34 | 34/34 |
| Chromium，跨部门任免、普通管理员、登录拒绝、Qwen 登记及 P4 管理页面 | 5/5 | 5/5 |
| 仓库与边界检查 | 通过；326 个受管文件、0 个边界错误 | 通过；326 个受管文件、0 个边界错误 |

首次新增用例运行时，两端 Python 各 33/34、Chromium 各 4/5。原断言混用了两个接口的拒绝契约。工程师目录对范围外查询返回 `403 QUERY_SCOPE_DENIED`，管理端部门预览对未开放部门返回 `422 DEPARTMENT_NOT_OPEN`。浏览器原断言也将原生 `option` 的禁用状态误判为启用。分别核对实际错误码及选项的原生 `disabled` 属性后，按上表复验。仓库元数据使用 WSL Git，原生 Windows 的仓库检查沿用上文方式。企业账密、真实 Oracle 和现场安装留至 P5。

```text
python -m unittest tests.test_employee_login tests.test_employee_permissions tests.test_duty_capability_cards tests.test_employee_conversation_access tests.test_capability_directory
node node_modules/@playwright/test/cli.js test tests/e2e/employee-login.spec.js -g "company-wide platform administrator|personal administrator narrows|sign-in errors|local Qwen registration|P4 administrator reviews"
python scripts/check_repository.py
git diff --check
```
