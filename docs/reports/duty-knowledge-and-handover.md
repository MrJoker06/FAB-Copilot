# 值班知识与部门交接开发验收记录

2026-12-15 · [设计](../duty-knowledge-and-handover-plan.md) · [专项台账](../todos/rag-knowledge.md#值班知识与交接专项) · [接口约定](../literag-integration-contract.md) · [安装与回退](../manual-update-guide.md#2026-12-15-值班知识与交接候选)

开发候选起点为 `feat/pe-ee-duty-workspace` 的 `34fc925a712cddfa0fec850e6571161bab0d15d7`。2026-12-16 登记开发源码提交 `d1e9c698d8c1b493774222d2742b9dac58eecc6a`。累计交付树 `5ca327e71c6159b18fdbef884d33df0a396df7e2` 与离线验收候选一致。[DIFF](../../DIFF) 始终从 B002 `2148281fc7134cfbab5a5cabd39ccfa42fcf2a2f` 比较。先复原上次 182 个交付文件对应的树，再逐阶段叠加明确的交付路径，最终从固定 B002 直接生成 237 项净变更。用临时索引对补丁正反重放，两端树相等。另按工作树独立纳入 86 个受跟踪变更和 20 个新增交付文件，核对应用、前端、依赖、启动器和两份边界清单，未发现遗漏。未更新 main、公司部署或现场基线。

## 2026-12-16 同步前复验

- 逐文件核对 86 个已跟踪变动和 20 个新交付路径，均与 12 月 15 日候选一致。配套 47 个测试及脚本路径只随开发分支维护。直接比较 B002 与源码提交的交付路径，补丁与候选逐字节一致，正反重放恢复两端完整树。未增加或升级第三方依赖。
- 两端按下文第一组命令复验 91 项，均通过。另取下文第二组的启动、持久化两模块和第三组的十个模块（不重复运行 `tests.test_knowledge_retirement`），共 92 项。WSL 92 项通过，Windows 90 项通过、2 项符号链接用例按条件跳过。包括真实离线 OCR 子进程、临时目录原生启动和存储重启。两端 Node 控制器 13 项及浏览器联测、独立重启通过。WSL 仓库检查和两项边界检查通过，MOD-003 覆盖 341 个文件，错误为零。
- Windows 沙箱中第二组复验首次有 2 项断言失败、3 项错误，涉及临时路径大小写、文件占用及隔离安装。原生 Windows 以同一解释器与用例重跑通过，仅上述 2 项跳过。WSL 第一组初次通过时出现日志写入报错，使用独立临时日志目录复跑 91 项通过，未再报错。WSL 默认 Node 18 未能启动 Playwright，改用已安装的 Node 22.22.2 完成浏览器验证。以上均未改产品代码或测试预期。
- 本轮未重跑完整安装矩阵、独立模块制品、稳定版完整门、Live 或公司联调。此前的验收范围及 DK-10 限制见下文。

## 已验证的行为

| 阶段 | 实际入口、独立预期与结果 |
| --- | --- |
| DK-01～02 | `tests/literag` 在回环端口提供独立网页和真实 SQLite FTS 检索。按 `POST /internal/v1/knowledge/retrieval` 和配套目录、详情、别名接口校验 OpenAPI、请求 ID、服务端身份、来源和参数。业务 Tool 的 limit=5 和检索候选数 30 分开。换语料后命中新词，原令牌不能访问第二个实例 |
| DK-03 | 超级管理员配置知识入口，部门管理员只能改授权范围。未批准地址、过期修订及跨部门变更被拒。PH、ET 分别登录 iframe，未开通工号不返回入口地址。页面切换销毁旧 frame，独立打开由用户点击。拒绝嵌入时有备用入口，非当前子页的就绪消息无效。未改公司登录流程 |
| DK-04 | `search_knowledge` 复用 Tool 调度与受信后端登记。页面配置与检索授权分离。HTTP 适配器按主体获取短期凭证，不向检索源提供私图或整段会话。未选外部来源时保留既有工厂知识与案例路径。未自动登记 liteRAG |
| DK-05 | 浏览器粘贴、拖放、文件选择、删除预览、红蓝双图和刷新后选一张追问通过。调用合成接口实际解码图片块，顺序改变时颜色顺序改变，使用量来自测试响应 433 输入和 8 输出。原图不进知识索引或普通文字历史。跨人和跨会话被拒，同编号重试只发一次，换图冲突。禁用授权、无效内容和超预算时上游收到 0 次请求。服务失败后可在同会话重试，永久删除会话后附件内容清空 |
| DK-06 | 旧个人模块、上传队列与索引恢复退出。兼容接口保留认证，认证后返回 410 和 `PERSONAL_KNOWLEDGE_RETIRED`。启动前放入未完成删除任务和合成原件，启动后未挂载个人库，数据库与原件字节不变。新实例不创建个人库。个人检索要求直接说明停用，工具调用为 0。受限历史只读且标题、摘要与结果遮蔽。保留显式旧存储维护、认证设置和共享文档处理。验证共享上传、下载、停用、失败恢复、部门可见性与撤权 |
| DK-07 | PH 的 MOCK003 发布，MOCK004 复核、接手、补记和交回。已读按工号保存，重试不重复建帖，并发接手只允许一个成功。对 10 月 8 日 01:30 的观察按 10 月 7 日夜班筛选。ET 支援 PH 后仍不能读取 PH 留言或图片。调岗测试保留原 Cookie，模拟已过既有 5 分钟人员缓存，复核后原作者失去原部门权限，接班人仍可操作。另测通知过期、管理范围、留痕、未知班次和独立图片分享确认 |
| DK-08 | 开班页、留言板和助手读取同一事项，助手读后仍显示未读。同步列表和流式详情分别由 `list_shift_messages` 和 `get_shift_message` 调度。关掉 Tool 后旧会话只读，回答不再展示原帖。只查留言不访问 RAG 或生产源。混合问题给出留言、现场未核实和正式依据未查的提示，需另问业务数据或 SOP，未做并行多源核查。助手不能替人发布、接手或关闭 |
| DK-09 | 两端独立安装基础及完整环境。实际启动，完成工号登录、问答、引用、看图协议、交接。停掉测试服务并复用原临时状态目录重启，仍能独立登录、查看接手状态、开班待办和本人聊天图片。独立导出目录不含测试服务及开发脚本也能启动 |

### 知识接口 L1～L6

- L1、L2 用相同问题分别查 PH 和 ET，PH 见 KB-101、CASE-201，ET 见 KB-102。交班须知均可读取 KB-100。限定单来源、压到一个候选时，异租户、草稿及未验证案例均未进入结果。
- L3 以「对准复核记录应包含什么？请查 SOP」发同步和流式请求。PH 得到量测时间和复核人，定位 KB-101 第 2 页第 3 版。ET 得到转入时间及批号。浏览器点击来源打开获准原文。
- L4 实测空集合、过期身份、服务拒绝、超时、错误请求 ID 和版本不一致。停用本地 Tool 后访问检索、目录、详情均返回 403，测试来源调用为 0。服务拒绝与空集合分开，未回退其他知识库。
- L5 使用真实获准的合成记录重复 12 组，走 `ResultAccessRun.render` 触发卸载和 SQLite 保存。首屏可读且有下一页。撤去上游身份后，相同请求编号重试、下一页均为 403，历史不显示旧原文。放大量由隔离测试注入，未让真实模型生成大结果，未改变回读策略。
- L6 换第二地址和第 4 版文档，结果为新内容，第一地址调用为 0。停止所选服务后详情读取失败，原地址调用仍为 0，问候与人工留言列表可用。

上述为分层证据。同步和流式覆盖正常问答，故障注入按接口、适配器与权限入口分别验证，未穷举所有故障与浏览器、同步、流式三种组合。

## 复验入口与环境

使用 Windows 原生 `.venv-win` Python 3.13.5 和 Ubuntu 24.04 WSL Conda `fab-insight-agent` Python 3.11.15。测试进程指向不存在的项目与工作区环境文件，数据库、语料、工号、图像与模型响应均为合成数据。浏览器脚本创建独立实例、随机口令和临时目录。下列命令在仓库根目录执行，Python 路径使用各平台自己的解释器。

```text
python -B -m unittest tests.test_shift_board tests.test_knowledge_retirement tests.test_chat_images tests.test_literag_integration tests.test_literag_service tests.test_duty_knowledge_contract tests.test_duty_workspace_management tests.test_model_compatibility tests.test_knowledge_search_adapters tests.test_knowledge_search_runtime tests.test_knowledge_decision tests.test_employee_conversation_access
python -B -m unittest tests.test_knowledge_decision tests.test_persistence_separation tests.test_startup_script
python -B -m unittest tests.test_personal_job_sse tests.test_personal_knowledge tests.test_personal_knowledge_module_boundaries tests.test_storage_identity_ports tests.test_knowledge_evidence_module_boundaries tests.test_browser_test_server tests.test_knowledge_retirement tests.test_ocr tests.test_api_router_boundaries tests.test_runtime_storage_separation tests.test_version_contract
python -B -m unittest tests.test_factory_search_contract_portable tests.test_retrieval_policy_portable tests.test_knowledge_search_portable tests.test_tool_sources_portable tests.test_skill_releases_portable tests.test_agent_assembly_portable tests.test_portable_units tests.test_module_release
node --test tests/app_core.test.js tests/app_controllers.test.js
node tests/literag/browser.js <当前环境的Python解释器路径>
```

如需独立复核服务，进程内临时设置测试专用的 `LITERAG_TEST_PASSWORD`，运行 `python -m tests.literag.service --port 8765`。服务只监听本机，退出时释放临时库。联合测试由浏览器脚本自动启动，正式应用不导入此服务。

本机截图及机器报告在被忽略的 `runtime/quality/dk-review/`。其中 `windows`、`wsl` 及带 `basic-`、`complete-` 前缀的目录包含 `knowledge-1440.png`、`knowledge-390.png`、`board-1440.png`、`board-390.png`。制品验收记录为各平台的 `release-combined.json` 与 `release-application_storage.json`。不随交付包分发。

### 分组结果和复验说明

各组可重叠，不能把分母直接相加。下表前四行的顺序对应上述 Python 命令。

| 定向范围 | Windows | WSL |
| --- | --- | --- |
| 知识、图片、交接、原有问答与连续授权 | 91 通过 | 91 通过 |
| 决策、持久化、启动 | 35 通过，2 跳过 | 37 通过 |
| 退役、旧存储、共享解析与 OCR、API | 67 通过 | 67 通过 |
| 模块切片和交付清单 | 30 通过，1 跳过 | 31 通过 |
| Node 页面控制器 | 13 通过 | 13 通过 |
| 浏览器联合验收和独立重启 | 通过 | 通过 |

- 原生 Windows 无文件符号链接权限。两个启动器测试及一个移动模块声明文件越界测试按条件跳过，WSL 实际执行。原生 FastAPI TestClient 有上游弃用提醒，本轮没有变更依赖。
- 基础环境与完整环境分别从独立空目录按本平台缓存离线安装，使用 `python -m pip install --no-index --find-links <wheel目录> -r <入口清单>` 与 `python -m pip check`。WSL 完整环境还从已有 uv 离线缓存补齐 `packaging==26.2`。两组合计四个环境实际执行原生启动与文字层、混合 PDF 验证。两端完整环境额外执行 `tests.test_ocr.OfflineOCRTests.test_real_rapidocr_offline_smoke`，子进程识别通过。Windows 验证使用原生 Python 3.13.5，原 Windows Conda 3.11 的 ONNX DLL 初始化异常与进程崩溃未复验，不能据此推断已解决。
- 使用 `python scripts/build_module_release.py --output <新目录> --build-id dk09-dev`。在仓库外的临时目录运行 `python -I <交付目录>/verify_module_release.py --delivery <交付目录> --work-dir <独立环境> --report <报告> --wheelhouse <离线目录>`，第二次将 wheelhouse 参数换为 `--demo application_storage` 并另建独立环境。两端的 Tool 与 Skill 组合、模型传输、应用状态存储分别通过。清单共 350 个成员，未带入 liteRAG 与已退役模块。此处验的是拆分制品，整套前端由原生启动和浏览器另验。
- 复核旧测试时发现清单断言停在 336，独立复算开发起点已有 348 个成员。新增 17 个应用源码、移除 15 个，结果 350。五个独立模块的源码并集为 185，含资源 190，文件集合未变。旧私有索引用例改为验证不再创建与恢复、旧数据保护和访问拒绝。光刻演示夹具去掉无效的旧个人归属，未改诊断流程。
- 过程中一次联合浏览器验证暴露弹窗重开时序问题，另一次重启在 1280 像素发现留言板标签拦截开班按钮。修正后在 1440 和 390 像素走完整操作，701、980、1280 像素追加未读徽标位置和点击检查。调岗测试最初忽略人员缓存，改为按实际刷新边界验收。普通文字 `personal-settings` 曾被当成私库定位符，已修正历史展示与续聊复核，保留真实旧 UUID、标注引用和结构化个人来源拒绝用例。

## 限制和现场待办

- 未调用公司 RAG、MES、真实模型、生产账号或外部收费接口。没有验证单点登录、共用电脑切换后的公司 Cookie 隔离、企业身份签发、真实视觉精度或实际图片计费。未授权的图片请求不自动改模型或改 OCR。当前视觉许可只接受明确绑定的回环或私网 IP 字面地址，内网域名仍须先明确受信策略。
- 工号主部门沿用人员目录缓存周期，不能承诺调岗即刻反映。业务支援不开放留言板。真实 PostgreSQL、生产并发、厂内班表及旧实例资料对账未验。缺少来源标记的手工复制文字无法可靠追溯。保留全部旧原件，禁止自动共享。
- 未修改用户的 Qwen、凭据、默认选择或环境文件。按日常开发范围执行定向验证，未执行完整质量门、Live、远端 CI 或正式部署。DK-10 现场联调、真实盲测、资料接收、回退及签收仍待授权。
