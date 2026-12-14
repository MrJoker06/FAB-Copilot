# P4 值班工程师能力目录与技能发布

开发起点为 P3 交接提交 `16497fc72281c9ded748dd79a5956ee49023b5d6`。目标源码为 `d728568a797b4df3445e363f8d93800b5ae26e7b`。本阶段使用本机模拟身份、合成数据和隔离实例。交付源码的完整提交号、累计补丁、安装与回退步骤见[内网更新记录](../manual-update-guide.md#更新记录)。阶段通过条件见[权限开发方案](../duty-access-control-plan.md#p4-卡片目录与装配)。

## 工程师如何使用

在「所有功能 → 工具与技能」查看主部门和通用卡片，可切换支援部门或「全部可用」。同一项共享 Tool 按标识去重，同名 Skill 各自显示归属、用途和版本。说明型 Skill 在卡片中阅读，参考文件按当前权限打开。

浏览目录后直接提问，聊天仍按问题确认部门。点击「在 WET 范围使用」才会开启新对话并带入 WET、技能标识及版本。工程师还可以在聊天中改选技能，改选后会清除原卡片带入的部门。自动匹配产生多个候选时，工程师可以在输入区选择具体流程。

## 管理员如何装配

| 操作 | 发布或执行时的行为 |
| --- | --- |
| 注册 Tool | 从已部署的可信实现中选择，查看输入输出和依赖它的技能，确定通用或所属及共享部门，保存后生效。管理员的管辖范围由服务端核对。 |
| 导入说明或 ZIP | 标准 `SKILL.md` 可以独立成为可读指引。单技能 ZIP 可含执行清单及参考文本。草稿展示说明、文件、版本、工具依赖及所选部门的缺项，允许取消。 |
| 发布草稿 | 核对草稿所属账号、租户、有效期、原登记和拟开放范围。两个管理员依据过期状态发布时，后提交者需重读。已使用的版本号对应固定内容。发布 Skill 不会授予 Tool 权限。 |
| 部门预览 | 管理员只可预览管辖部门。目录逐部门核对依赖，工程师可见的缺依赖卡片标记「依赖未就绪」。执行还会重新核对当前身份、发布包和实际 Tool。 |

草稿自创建起一小时有效，每个租户内单个管理员最多保留 12 个有效草稿。导入沿用项目的安全资源路径和清单校验，从 ZIP 逐个读取受限大小的 UTF-8 文本。发布把资料写入实例能力库旁的独立版本目录，在同一 SQLite 写事务中更新登记、审计并消耗草稿。源码目录和部署的工作流由开发者维护。迁移时将 `capability_directory.db` 与旁边的 `skill-packages/` 作为一组停服备份。

## 定向验收

| 验证 | Windows 原生 | WSL |
| --- | --- | --- |
| Python，含卡片 HTTP、受限 Tool、员工权限、对话撤权、标准包、制品成员和实际 Cpk 调度 | 58/58 | 58/58 |
| Node，聊天与会话控制器 | 6/6 | 6/6 |
| Chromium，管理员导入与预览、工程师筛选与澄清、已有登记和一轮聊天选 Skill | 4/4 | 4/4 |
| 离开仓库，从目标源码导出目录用 `run.py` 启动，走 HTTP 登录、两端静态资源、草稿发布、部门隔离及受控 WET 查询 | 通过 | 通过 |

两平台分别用 Python 3.13.5、3.11.15 和 Node 22.17.1、22.22.2。浏览器使用各自平台的 Python 启动真实回环服务。原始本地日志放在忽略目录 `runtime/quality/`。

```text
python -m unittest -v tests.test_duty_capability_cards tests.test_capability_directory tests.test_employee_conversation_access tests.test_employee_permissions tests.test_employee_login tests.test_skill_standard tests.test_module_release tests.system.test_sessions_streaming.SessionsStreamingSystemTests.test_duty_skill_sync_stream_and_revoke_use_actual_dispatch
node --test tests/app_sessions_chat.test.js
node node_modules/@playwright/test/cli.js test tests/e2e/employee-login.spec.js tests/e2e/duty-management.spec.js -g "P4 |platform admin registers|engineer can apply a duty skill"
python scripts/check_repository.py
python scripts/check_module_boundaries.py
python scripts/check_modularization_boundaries.py
git diff --check
```

- PH 工程师查看已上传的光刻参考资料。缺少 `get_capability_trend` 时管理员预览列出缺项，真实聊天返回 409。注册后，手动选择和明确的光刻 Cpk 意图均运行同一发布流程，趋势工具实际成功，结果与保存的会话元数据一致。
- ET 工程师支援 WET 时，能看见两张「设备异常排查」和一张共享报警 Tool。仅浏览 WET 后发出模糊查询，首个请求没有部门参数，页面出现 ET/WET 选择。选 WET 后两条机台记录为 WET-B1、WET-B2；追问沿用该部门。支援到期后，WET 专有卡片消失，共享 Tool 仍可见，ET 对话可继续，使用 WET 的旧对话转为只读。
- 取消、越权发布、过期登记、重复版本内容不一致及无效包均有拒绝用例。逐项检查发布登记、文件与实际返回内容，缺少权限的报警查询未触及业务来源。

首次检查发现两个新增后端文件缺少归属，随后还发现 DB 候选顺序与来源台账缺项。补齐后双平台仓库检查通过，两个边界检查均为零错误。Windows 直接运行仓库卫生检查时，原生 Git 无法解析该工作树的 WSL 路径。复验使用原生 Python 的 `check_hygiene` 并将其 Git 读取交给 `wsl git`，随后运行相同的 `run_static()`。应用和浏览器验收均使用原生 Windows 解释器。

扩展的 WSL 工程师用例有一次达到 85 秒总时限，旧日志未定位到具体页面动作。补上页面初始化与发送按钮就绪的等待，并为请求等待设置独立时限，保留原用例总时限。最终 Windows 和 WSL 各执行一次，均为 4/4。分析变更 Python 文件的完整 Ruff 规则时，与阶段起点逐文件对照，保留 3 个既有提示，新增 0 个。

制品成员从 332 增至 334，受管应用文件为 326，独立 Profile 的成员范围沿用原定义。

公司账密、Oracle、MES、公司 Qwen 和现场安装留到具备相应条件时验证。P5 仍待现场环境。完整质量门仅在维护者确认稳定候选后运行。

## 2026-12-06 · 卡片尺寸与本地 Qwen 登记复核

管理端目录、部门预览和工程师目录共用同一卡片。常规字号下卡片为 288 × 256 CSS 像素，窄屏按容器收窄。查看简介、接口、指引或参考文件时，内容在卡片中滚动，状态和底部按钮保留在固定位置。缩小到 320 CSS 像素以及筛选到单张卡片均已验收。

本地工作台此前使用新的隔离实例，模型目录只包含两个内置模型。已将 B002 发布示例与两个旧本地实例的实际登记交叉核对，通过管理 API 向当前预览补登 `qwen38-27b-q4km`。两个 DeepSeek 条目的返回记录在操作前后相同。管理员已能看到 Qwen 的 Streaming、Tool calls、Thinking、Qwen 方言和默认 `xhigh`，原生多模态为关闭。工程师可选择该模型及「关闭、低、中、极高」。公司实例的模型登记、凭据和用户选择由现场保管。[本地模型配置说明](../local-qwen3.md)

| 定向验收 | 原生 Windows | WSL |
| --- | --- | --- |
| Python，能力目录、模型能力、思考配置和模型治理 HTTP 路径 | 23/23 | 23/23 |
| Node，控制器、思考档位和模型目录 | 18/18 | 18/18 |
| Chromium，卡片尺寸、滚动、部门隔离、模型重启及工程师下拉选择 | 7/7 | 7/7 |
| 仓库检查及两个模块边界检查 | 通过，326 个受管文件，0 个边界错误 | 通过，326 个受管文件，0 个边界错误 |

第一次运行的 6 个浏览器用例在两个平台均通过 5 个。新用例误把登记的默认档位当作聊天框首次显示值。在 Chromium 中重新加载 B002 的页面、思考控件与模型控制器后，确认后台默认值为 `xhigh`、聊天框初始值为 `off`，并验证四个选项均可选。按该基线补齐独立断言后，加入现有模型切换用例，两端均通过。真实本机预览也通过了工程师登录、卡片尺寸与管理员编辑能力窗口的只读核验。本轮覆盖模型登记与选择，未运行公司模型推理或完整质量门。

## 2026-12-07 · Tool 原生接口预览

工程师目录、管理目录、部门预览和登记表单共用「查看接口」。窗口按内容增高，到达上限后只滚动 JSON，按 Esc 或「关闭」回到原按钮。此交互参考 GitHub Primer 的 Dialog。原生 `description` 保留声明的语言，登记范围和依赖信息显示在接口外。[Primer Dialog](https://primer.style/product/components/dialog/)

在 Windows 和 WSL 的 Chromium 各运行 3 项定向用例，最终均为 3/3。用例将显示的 JSON 与后端 `mcp_tool_view` 的实际结果比较，覆盖有输出契约的 `get_equipment_health` 和省略该字段的 `read_lot_commonality_members`。同时核对 320 像素宽屏幕的边距、键盘滚动、恢复焦点、登记后保存、原 Skill 指引和 Qwen 模型选择。首次 WSL 验收遇到本机端口占用，在执行用例前停止；换用空闲端口后完成。两端均使用隔离的本机模拟实例。

```text
node node_modules/@playwright/test/cli.js test tests/e2e/employee-login.spec.js -g "catalog cards keep|P4 administrator reviews|local Qwen registration"
```
