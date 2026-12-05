# P1 工号登录与主部门验收

2026-12-06，`feat/pe-ee-duty-workspace`，开发起点 `397564a427fd8953cd7dde3a161d6b904c86023b`。原生 Windows 和 WSL 已通过本地模拟验收。阶段目标见[开发方案](../duty-access-control-plan.md#p1-工号登录与主部门)，交付目标及内网版本见[手动更新登记](../manual-update-guide.md#更新记录)。

## 本机试用

使用独立测试实例，两个终端任选其一。提示输入的是自行指定的临时模拟密码。模拟密码验证器仅在显式选择 `local_mock` 时使用，未配置测试密码时返回认证服务不可用。此模式只接受本机回环访问，与要求上游受信身份的 `FAB_REQUIRE_VERIFIED_IDENTITY=true` 同时配置会拒绝请求。

PowerShell 7，在项目根目录运行

```powershell
$env:FAB_EMPLOYEE_LOGIN_MODE = 'local_mock'
$env:FAB_MOCK_EMPLOYEE_PASSWORD = Read-Host '本次模拟密码' -MaskInput
$env:FAB_INSTANCE_ID = 'employee-p1-win'
$env:FAB_INSTANCE_ROOT = Join-Path ([System.IO.Path]::GetTempPath()) 'fab-employee-p1-win'
.\.venv-win\Scripts\python.exe run.py --source-mode worktree --host 127.0.0.1 --port 8896 --seed-days 1
```

WSL，在同一项目根目录运行

```bash
export FAB_EMPLOYEE_LOGIN_MODE=local_mock FAB_INSTANCE_ID=employee-p1-linux
export FAB_INSTANCE_ROOT="${TMPDIR:-/tmp}/fab-employee-p1-linux"
read -rsp '本次模拟密码：' FAB_MOCK_EMPLOYEE_PASSWORD
echo
export FAB_MOCK_EMPLOYEE_PASSWORD
.venv-linux/bin/python run.py --source-mode worktree --host 127.0.0.1 --port 8896 --seed-days 1
```

打开 `http://127.0.0.1:8896/`。用 `MOCK006` 应看到「MOCK006 · 主部门 ET」，退出后用 `MOCK011` 应看到 WET。`000042` 显示 PH 并保留四个前导零；`MOCK014` 可通过模拟账密验证，但页面提示其主部门尚未开放。所有这一批工号使用当前测试进程指定的同一个模拟密码。试用完关闭该终端。需要同时运行两个实例时为它们指定不同端口。账号全表见[开发方案的本地样例](../duty-access-control-plan.md#本地人员样例)。

## 实现与边界

| 环节 | 实际处理 |
| --- | --- |
| 认证与人员匹配 | 服务端先向密码验证器取得已确认的字符串 `ID_NO`，再用 `:id_no` 绑定参数对人员表做一次只读查询。表名及部门列由部署方提供。测试人员表在内存 SQLite 中构建，查询连接启用只读模式。工号不存在、主部门为空、重复、部门未开放均有明确结果。[身份契约](../../app/core/employee_directory.py) · [人员查询](../../app/persistence/personnel_directory.py) · [合成样例](../../app/demo_data/employee_directory.py) |
| 登录与注销 | `POST /api/auth/login` 登录，`GET /api/auth/me` 读取本人身份，`POST /api/auth/logout` 注销。写请求校验同源 Origin。浏览器持有 HttpOnly、SameSite=Strict Cookie，HTTPS 时附加 Secure。本机受控 HTTP 便于离线试用。应用运行 SQLite 的 `employee_login_sessions` 只保存随机令牌摘要、租户、工号、主部门及时间，成功重新登录会轮换本浏览器旧令牌。此阶段登录态采用实例 SQLite，即使聊天状态选择 PostgreSQL 试点也是如此。[HTTP 入口](../../app/api/employee_login.py) · [运行会话](../../app/persistence/employee_sessions.py) |
| 权限复核 | 新登录每次查人员来源。后续请求在 300 秒边界重新查询，临时中断暂停访问，恢复后使用新部门。确认部门关闭时撤销该登录会话。8 小时为模拟登录的绝对期限。模拟员工通过已有 Principal 进入受保护 API。请求头自报角色或部门、共享管理令牌均不能提升为管理员。P2 接入个人管理员和支援授权。 |
| 审计 | 实际审计文件在完整内容记录模式下仍省略登录请求的原始正文、认证头和 Cookie。成功请求可按验证后的工号关联。错误密码、查询异常与拒绝的请求字段有单独验证。 |

## 双平台结果

| 定向检查 | Windows 原生 | WSL |
| --- | --- | --- |
| Python 3.13.5 / 3.11.15，P1、既有身份、页面、路由、审计、能力目录和存储 | 59/59 | 59/59 |
| 原受信身份通过 Tool/Skill、检索与历史结果读取的系统用例 | 1/1 | 1/1 |
| Node 22.17.1 / 22.22.2，API 客户端与工作台初始化 | 13/13 | 13/13 |
| Chromium 真实表单、工作台、刷新、移动视口及退出 | 8/8 | 8/8 |
| 标准 `run.py` 以独立实例实际启动，MOCK006 登录、本人 ET、注销后 401 | 通过 | 通过 |

浏览器逐个输入七部门各一名 PE 和一名 EE，核对页面、本人 API 和注销后的拒绝。前导零工号单独验收。API 还核对各工号只能看到对应部门的测试报表，覆盖错误密码、认证中断、无人员记录、空部门、冲突记录、MFG、人员来源中断、凭据与部门声明伪造、跨来源写入及过期令牌。受控时钟验证第 299 秒和第 300 秒、转岗、绝对过期，以及服务器撤销与目录刷新重叠时不会恢复旧会话。服务端测试禁止非回环连接，浏览器测试使用独立服务、临时密码和隔离库。

每个平台激活对应的 Python 环境后，从根目录执行以下定向命令。Playwright 启动的 Python 子进程也应来自该环境。启动器实测使用上节参数、独立临时实例和动态空闲端口。仓库检查及两套边界检查使用 WSL Git 环境。

```text
python -m unittest tests.test_employee_login tests.test_identity_boundary tests.test_identity_contract_portable tests.test_api_router_boundaries tests.test_version_contract tests.test_display_materials tests.test_audit_policy tests.test_capability_directory tests.test_runtime_storage_separation
python -m unittest tests.system.test_sessions_streaming.SessionsStreamingSystemTests.test_verified_department_applies_to_tool_skill_retrieval_and_saved_results
node --test tests/app_core.test.js tests/app_layout_bootstrap.test.js
node node_modules/@playwright/test/cli.js test tests/e2e/employee-login.spec.js
python scripts/check_repository.py
git diff --check
```

第一轮在 Windows 意外拦截了 Python 事件循环自身的回环连接。调整离线夹具后，两端共同暴露了登录附带多余字段时返回 500 的问题。已有异常处理转发时覆盖了请求对象，已修复并验证返回 422。Windows 浏览器夹具还先后遇到监听就绪超时、日志文件占用和服务退出超时，其中一轮页面 8 项通过但进程退出码为 1。最终改为由服务明确报告端口、用独立实例的停止文件结束服务并关闭日志，两端最终的 8 项及进程退出码均通过。Windows 既有 Starlette TestClient 弃用提示仍会输出。

本阶段未运行稳定版本完整质量门、真实模型、公司认证、Oracle 或现场 TLS 部署。真实账号验证协议、人员表实际列名、名单时效和正式会话期限留至 P5。本阶段验收覆盖员工登录，后续 P2～P4 和企业级 AUTH 任务继续由[身份与权限清单](../todos/identity-security.md)跟踪。
