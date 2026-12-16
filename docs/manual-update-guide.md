# FAB-Agent 内网手动更新手册

公司电脑可以用本地文件更新，全程无需访问 GitHub 或安装 Git。开发端负责给出**从哪个版本更新到哪个版本、要带什么文件、怎样确认生效**。现场人员在确认实际运行版本后选择对应条目。交付时将本手册的副本与更新文件一起带入内网。

根目录 [DIFF](../DIFF) 记录依赖变化及内网基线到本地目标的累计逐行差异，交付时与本手册一并提供。

## 内网同步基线

| 基线编号 | 固定 Git 提交 | 登记日期 | 现场记录 |
| --- | --- | --- | --- |
| B001 | `e1650f7d8b93a2ab518272cf8681b0910fc6bc13` | 2026-12-05 | 首次核对前的参考版本，已由 B002 接替 |
| **B002** | `2148281fc7134cfbab5a5cabd39ccfa42fcf2a2f` | 2026-12-05 | **当前内网已安装版本**，由维护者确认。实际安装日期和现场测试结果未提供 |

维护者确认内网安装的是创建根目录 `DIFF` 前的最新版本。按香港时间，该文件创建于 2026-12-03 19:48:42。工作树 HEAD 于 2026-12-01 10:05:34 更新到 `2148281`，创建文件时仍指向该提交。此前的前端改版已包含在 B002 中。当前累计差异从 **B002** 直接比较到身份认证 V2.1 源码提交 `f84a22ebe32474e36a314add026603858d3cceb6`，累计交付树为 `7a50e095adc776cc8036cc4cd2935877feebac9c`。共 246 个交付文件，新增 63 个、修改 165 个、删除 13 个、重命名 5 个。仅开发端验证，现场未部署。上一轮比较到[值班知识与交接候选](#2026-12-15-值班知识与交接候选)，源码提交为 `d1e9c698d8c1b493774222d2742b9dac58eecc6a`，累计交付树为 `5ca327e71c6159b18fdbef884d33df0a396df7e2`。2026-12-16 已逐项核对提交与交付树，现场未安装。共 237 个文件，新增 54 个、修改 165 个、删除 13 个、重命名 5 个。删除与重命名限程序文件，原件、索引和业务库不在交付清单中。

更早一轮从 B002 比较到源码提交 `b346227213c51e9023be6285a3afc0023e6eeef7`，共 182 个交付文件，新增 39 个、修改 143 个。删除与重命名均为零。此次目标包含 FAB-P0-1 指标与展示、GaN 值班数据、按服务协议登记模型、聊天用量圆环（含最近请求的分类估算和服务计量）及此前的现场待同步内容。上下文圆环随草稿估算普通对话预算，上次请求计量单列。更新 frontend 后刷新页面，输入和清空草稿核对圆环；回退可还原上一版前端，无配置和数据迁移。圆环改动与下述 GaN 换库独立验收。同步到 Git 不改变现场版本，现场仍为 B002。

### 2026-12-16 · 身份认证 V2.1 本地候选

1. 保持 B002 登记不变。停服备份原程序、实例状态和授权库、模型登记与本地 Qwen 配置。仅按 DIFF 文件清单搬运。禁止覆盖现场 .env、模型凭据和已有数据库。当前代码已移除 Java 模拟目录，正式接入和本机演示均无需 JDK 或 JAR。测试账号、测试证书与开发脚本不搬运。
2. 保持原基础或完整依赖。LDAP 主机另备 ldap3 2.9.1 和 pyasn1 0.6.5 两份通用 wheel，使用目标 Windows/Linux Python 3.11 执行 `python -m pip install --no-index --find-links <离线目录> -r requirements-ldap.txt` 和 `python -m pip check`。预览、应急和显式本机 Mock 无需 LDAP 包或 OCR。仅开发测试清单额外引用同一 LDAP 客户端，以执行离线单元测试。
3. 由运维配置 FAB_EMPLOYEE_LOGIN_MODE=verified、FAB_EMPLOYEE_PROVIDER=ldap、FAB_LDAP_URI（ldaps）、FAB_LDAP_CA_FILE（绝对路径）、FAB_LDAP_BASE_DN 与 FAB_LDAP_BIND_DN，绑定密码通过受保护环境 FAB_LDAP_BIND_PASSWORD 注入。按模板核对登录名、唯一工号、姓名、主部门和岗位属性。未映射岗位不能进入开班检查，切勿根据部门猜测。管理员由 FAB 授权，保留原角色范围与首位超管规则。非回环 Web 监听必须分别提供 FAB_HTTPS_CERT_FILE、FAB_HTTPS_KEY_FILE 绝对路径，保护私钥。LDAP 的信任 CA 与站点证书用途不同。
4. 使用匹配源码快照的 run.bat 或 run.sh，检查未登录转登录、错误密码和错误 CA 被拒、工号前导零、部门/岗位、限制管理员跨部门及模型管理。检查两标签页退出后重新手输，8 小时上限保持不变。旧 FAB_ADMIN_API_TOKEN 不再授予权限。新旧快照不匹配时停机核对发布目录，未提交的开发改动仅在隔离环境用 --source-mode worktree。
5. 快速演示仅使用 quick_start.bat 或 quick_start.sh。默认临时，--keep-data 复用本机同端口隔离演示目录，重启后重新签发一次性入口。确认小满的 PH 留言板和开班，检查旧登录失效。不得向预览导入真实凭据、业务资料或现场库。需要手输模拟工号时，在隔离的本机测试实例使用 local_mock 与临时测试密码。旧测试目录的隔离模式已退役，启动前清除旧测试进程参数，不要将其复制到正式环境。
6. 运维在本机单独保护 runtime/recovery，运行 `python run.py --recovery-init` 交互初始化，故障时另启 `python run.py --recovery`，本机一次性入口后仍需应急密码。恢复页面只提供独立诊断、审计、应急密码轮换与退出，不重置正式超管。主库与 LDAP 仍由其运维方排障。
7. 回退时停止新进程，恢复备份的程序、原环境和对应状态，重新验证旧版访问控制后再开放。禁止把应急凭据、演示数据、测试 CA 或生成账号写回正式实例。真实 AD、内网证书、人员属性、岗位及服务环境仍需现场验收。

| 发生的事 | 如何更新 |
| --- | --- |
| 开发端形成新的可交付版本 | 从当前固定基线提交直接比较到新目标，重新生成依赖说明、文件清单和补丁。同一文件多次修改只保留净变化。 |
| 当前候选首次进入提交并同步远程 | 核对候选树与该提交在交付路径上的文件内容、模式和增删一致，随后登记完整目标提交号。仅提交手册或 `DIFF` 时沿用对应的源码目标。 |
| 现场补充当前版本的验收记录 | 在当前基线行补记实际日期和范围，继续使用同一编号。 |
| 现场验收了另一个完整版本 | 追加下一基线编号，登记实际提交、日期和范围并保留历史行。从新基线重算到最新目标。若两端交付内容相同，保留版本和依赖栏并注明“无待同步运行文件”。 |
| 现场只更新了前端或部分模块 | 在对应交付条目记录已装模块及版本。项目整体基线继续沿用，直至完整交付范围得到确认。 |

## 更新记录

### 2026-12-15 值班知识与交接候选

**现场仍为 B002。** 当前仅有[隔离实例的离线证据](reports/duty-knowledge-and-handover.md)。升级会停止个人知识库入口。公司 RAG 身份、图像理解盲测、旧资料保全和回退须按 [DK-10](duty-knowledge-and-handover-plan.md#dk-10-公司联调与切换) 分别签收。未满足时保留现用版本，禁止直接覆盖。

1. 先确认版本和实例根目录。在副本上检查个人资料与共享资料是否仍混库、个人任务有无在途或待删除项。停旧进程后成套保全原程序、实例状态库、原件、索引、任务、结果库、共享目录、模型配置及其凭据路径。混库或归属不明时先对账，禁止自动迁移、清理或转共享。不要用旧服务与候选并发读写同一实例。
2. 仅将根目录 [DIFF](../DIFF) 清单中的运行资源同步到新程序目录。重命名与删除限清单中的旧代码，勿清理数据目录。前后端须同步更新，不能仅覆盖页面。测试用的 liteRAG、模拟账号、样本库、测试脚本和开发资料不进入正式包。保持现有模型登记、默认选择、本地 Qwen、思考参数和密钥引用。
3. Python 包版本范围不变。三个 requirements 文件一起带入。为对应操作系统与 Python 版本准备离线 wheel 及传递依赖，在独立环境用 `python -m pip install --no-index --find-links <离线目录> -r requirements-base.txt` 安装基础组合，随后运行 `python -m pip check`。完整组合将入口换为 `requirements.txt`，内含基础与 `requirements-ocr.txt`。已有完整环境不必卸包。基础组合保留聊天图片、共享文本及带文字层的 PDF。扫描页、混合 PDF 和图片 OCR 依赖可选组件。原生库异常时设 `FAB_SHARED_OCR=off`，实际验收完整包时需另跑识别样本。不可把缺页当成功。Node 与启动平台无新增要求。
4. 会话状态库初始化新增聊天图片元数据与内容、部门留言、事件、已读和独立部门附件表。普通启动不建个人库、不恢复旧任务。先在副本用原平台的启动入口检查登录、文字问答、工厂与历史资料、旧会话权限和共享上传。旧个人 API 认证后应返回 410。混合资料和原索引按备份核对，不能从个人资料退役推导出可以删库。
5. 浏览、Tool、图片、留言独立启用。下表各项均须使用现场核准值。完成配置后验证两个部门、两个工号、退出换人、撤权、重启和断开外部系统的表现。

| 能力 | 现场启用条件与检查 |
| --- | --- |
| 公司知识页 | 部署端 `FAB_KNOWLEDGE_PORTAL_ORIGINS` 以逗号分隔精确来源。超级管理员在共享资料管理配置地址、备用地址、模式和部门。应用状态库旁的 `knowledge-portal.json` 一并备份。嵌入身份隔离未经验证时只允许独立打开 |
| 公司知识检索 | 由后端显式登记受信 HTTP 适配器和按工号签发的凭据来源，`FAB_FACTORY_SEARCH_BACKEND` 选已登记名称，再授予 `search_knowledge`。仅配置网页不会开通检索。失联不得自动查其他库 |
| 私聊图片 | `FAB_CHAT_VISION_DEPLOYMENTS` 默认无授权。仅纳入验证通过的内部部署，JSON 数组元素须精确匹配 `model_id`、`provider_model`、`api_format`、`base_url`，另给实测上界 `max_image_tokens`。当前要求回环或私网 IP 字面地址、有效窗口、已发布的原生多模态能力与双图检查。无授权时图片不能发往模型 |
| 留言与开班 | `FAB_SHIFT_BOARD_DEPARTMENTS` 留空关闭，按逗号列出已核准部门。仅在确认东八区 08 时和 20 时交班后才设 `FAB_SHIFT_BOARD_SCHEDULE=day-night`。未配置班表显示未知。助手读取还需独立登记和授权 `list_shift_messages` 与 `get_shift_message`，不授权也可人工交班 |

**回退**　可先停用知识页、恢复原检索源、撤去图像授权或清空留言开放部门。完整回退先停候选服务，另存新增留言、图片与会话状态供对账，再恢复同一时点的程序、环境、配置和存储副本。禁止旧进程对着新状态库试跑，禁止直接覆盖现场新增记录。核对登录、原资料和会话后再恢复使用。开发端补丁反向重放未涉及任何现场数据。

### GaN 值班模拟数据

开发候选已从 `gan-duty-v1` 变为 `gan-duty-v2`。这不改变 B002 的现场版本。两者均不需要新增依赖。要试用新版开班记录，选择本地合成来源 `FAB_DATA_PROVIDER=synthetic`，并为该实例设置 `FAB_DUTY_CHECKLIST_SOURCE=gan`。固定 `FAB_SIMULATION_END_DATE=2026-12-11` 即可重现下表。留空的开班来源仍报告不可用，原有 `demo` 仍然只提供独立契约样例。

| 地点 | 核对操作（UTC+8） | 可见结果 |
| --- | --- | --- |
| 开班检查 → PE → 2026-12-11 夜班 | 将回看时间先设为 21:00，再设为 22:00。展开「暂挂 / 重点 Lot」，打开报表并带入助手。 | 前者无 Hold，后者显示 `GN-261211-04` 于 21:28 暂挂、没有放行记录。报表与聊天保留原时间及部门范围。 |
| 开班检查 → EE → 2026-11-14 夜班 | 分别回看 20:08 和 20:35 的「设备处置记录」。 | 前者仍在维修，后者已有 20:30 恢复待机记录。19:34 的自恢复预警和 19:50 起的 40 分钟停机属于不同记录。 |
| 开班检查 → PE → 2026-11-14 白班 | 对比 13:39 和 13:40 的「制程量测与复测」。再看 11-15 白班。 | `GN-261114-01` 的独立复测在 13:40 才回报 3.2 µm。`GN-261115-01` 在样本截止前未回报。两批均保留初测。 |
| SOP&历史case | 在 SOP 查「GaN 外延」，在历史case 查 `CASE-GAN-CVD-001`。 | 新的空白模拟实例建立两份 SOP、两则案例及其索引。报表目录中旧的静态报表保留原日期，开班检查链接打开按身份复核的明细。 |

v2 只为开发提供新增的复测、工单、设备状态和同批标识。现有实例不会自动换库或重建资料索引。要保留自有知识库时，不要执行全量参考资料重建；可以在独立空实例验收新资料。开发树本次仅向既有资料库追加两份合成文档、四段正文和两则案例，不替换旧条目或更改原引用。现场选择自行发布资料的方式。回退班次展示时恢复原 `FAB_DUTY_CHECKLIST_SOURCE` 及配套源码和三份业务库；旧版不能解析新版回放引用，请保留需要回看的 v2 样本。

此候选无包依赖变化。正常升级只更新源码，不复制开发数据库，也不对公司库执行生成器。已有实例的会话、权限、上传、知识与 Qwen 配置保持原状。需要试用时，在新实例使用工作树源码启动，默认生成截止 UTC+8 当日的 30 天履历。设置 `FAB_SIMULATION_END_DATE=2026-12-11` 可复现本次样本。实例路径相同的重复启动会保留已有数据。

只有在已停服、确认是本地合成数据且需要原地换样时，先配套备份三份制造、设备、质量文件，再运行下列命令。`--directory` 指向该实例的业务库目录。目录中的知识库和应用状态不在替换范围。遇到未识别档案、缺库、未收束的 WAL 或跨批次数据应先调查，不能直接删除旁文件。

```text
python -m app.demo_data.gan_publish --directory data/departments --days 30 --end-date 2026-12-11 --replace-demo
```

验收时，在制造总览查 2026-11-12 至 2026-12-11，再到相关性分析查询 `GN-261204-03` 和 `GN-261204-04` 的 OPEN 刻蚀。应能区分两个 chamber 及部分缺失的晶圆分配。回退时停服，还原同一套旧业务库与对应源码；不要替换模型、知识、会话或权限库。发布器在离线暂存目录完成生成和校验，普通写入错误会尝试恢复原件；进程或主机在换库过程中强制中断时，按备份整套恢复。此记录是开发验收，没有推进 B002 现场基线。


| 来源分支 | 适用旧版本 → 目标版本 | 更新范围 | 现场状态 |
| --- | --- | --- | --- |
| `feat/pe-ee-duty-workspace` | `e1650f7` → `2148281` | 用户端与管理端前端，12 个运行文件 | 已包含在内网现装版本 B002 中 |
| `feat/pe-ee-duty-workspace` | B002 `2148281` → 源码提交 `09beaa6` | 累计 11 个运行文件，含 10 个 Python 文件和 1 个聊天展示文件 | 开发端定向验收完成，待内网安装与验收 |
| `feat/pe-ee-duty-workspace` | B002 `2148281` → 源码提交 `ea5e043` | 累计 31 个交付文件。新增 7 个、修改 24 个，含本地工号登录、配置模板及此前的结果卸载 | Windows 和 WSL 本地模拟已验收。现场仍为 B002，公司认证与 Oracle 待 P5 |
| `feat/pe-ee-duty-workspace` | B002 `2148281` → 源码提交 `935dc7e` | 累计 43 个交付文件。新增 10 个、修改 33 个，包含个人管理员、部门支援及此前两批改动 | 双平台本地模拟和仓库外启动已验收。现场仍为 B002 |
| `feat/pe-ee-duty-workspace` | B002 `2148281` → 源码提交 `73b7efa` | 累计 68 个交付文件，新增 17 个、修改 51 个，含员工对话持续授权、ET/WET 模拟查询与配套前端 | Windows、WSL 已在本机验收，现场仍为 B002 |
| `feat/pe-ee-duty-workspace` | B002 `2148281` → 源码提交 `d728568` | 累计 72 个交付文件，新增 21 个、修改 51 个。含 P4 工程师与管理端卡片、部门预览、Tool 注册、Skill 导入和发布 | Windows 与 WSL 本地模拟已验收。待内网安装，现场仍为 B002 |
| `feat/pe-ee-duty-workspace` | B002 `2148281` → 源码提交 `e6ad9ed` | 累计 72 个交付文件，新增 21 个、修改 51 个。本次统一卡片尺寸，并复核 B002 本地 Qwen 登记 | Windows 和 WSL 定向验收通过，现场仍为 B002 |
| `feat/pe-ee-duty-workspace` | B002 `2148281` → 源码提交 `3faedcc` | 76 个累计交付文件。应用与前端等 72 个、模块包构建输入 3 个、仓库交付约定 1 个 | Windows、WSL 定向验收及仓库外重建通过，现场仍为 B002 |
| `feat/pe-ee-duty-workspace` | B002 `2148281` → 本地候选树 `d0d53d6` | 累计 76 个交付文件，本批修改 4 个前端文件，增加 Tool 原生接口的非全屏查看窗口 | Windows、WSL 浏览器已验收，源码提交号待登记，现场仍为 B002 |
| `feat/pe-ee-duty-workspace` | B002 `2148281` → 装配首批源码树 `807bcf2` | 七个后端模块，累计 80 个交付文件 | 双平台本地定向验收与离线包通过，待现场安装 |
| `feat/pe-ee-duty-workspace` | B002 `2148281` → 合并候选树 `37d2cae` | 同时包含 12 月 7 日尚未提交的四个前端文件和本批装配更新 | 前端仍是独立在制改动，现场为 B002 |
| `feat/pe-ee-duty-workspace` | B002 `2148281` → 制造资产目录第二批源码提交 `7173e6f` | 共 100 个交付文件，新增 23 个、修改 77 个。含可信设备、产品、制程目录及范围授权 | Windows 与 WSL 本地验收，现场为 B002 |
| feat/pe-ee-duty-workspace | B002 2148281 → 本地候选树 388b468 | 累计 100 个交付文件；合入 Tool 详情、卡片布局、个人权限卡及人员库姓名读取 | Windows 定向验收通过，未做现场更新 |
| `feat/pe-ee-duty-workspace` | B002 `2148281` → 本地交付候选树 `fcc0c5e` | 累计 106 个文件。本批 20 个交付路径涉及后端模型窗口、用户端与管理端，以及离线包清单 | Windows 与 WSL 完成离线定向验收，待内网验证 |
| `feat/pe-ee-duty-workspace` | B002 `2148281` → 本地交付候选树 `c5a304c` | 累计 117 个文件。本批在上个候选上修改 31 个交付路径，涉及四种 API Format、工具续接和上下文圆环 | Windows 与 WSL 本机协议和页面验证，现场待安装 |
| `feat/pe-ee-duty-workspace` | B002 → 候选树 `d555054` | 在上一候选上调整管理端 HTML、CSS 与 JS。累计仍为 117 个文件 | 待现场安装 |
| `feat/pe-ee-duty-workspace` | B002 → 候选树 `ae7f321` | 更新 admin.html 和 admin.js。发布时勾选本模型开放的思考档位，默认值从勾选项中选取；编辑时回显已有登记。单独回退时恢复这两个文件。 | 待现场安装 |
| `feat/pe-ee-duty-workspace` | B002 → 候选树 `b6f1e31` | 思考能力登记、开放范围、工程师预览和请求编码联动。本批涉及 14 个交付路径。 | 待现场安装 |
| `feat/pe-ee-duty-workspace` | B002 → 候选树 `6309061` | 更新管理端模型表单的提示和布局。本批涉及 3 个前端文件，继续使用上一候选的后台预览接口。 | 待现场安装 |
| `feat/pe-ee-duty-workspace` | B002 → 候选树 `0c4046a` | 模型发布与编辑使用整行 JSON 输入区。本批涉及 2 个前端文件。 | 待现场安装 |
| `feat/pe-ee-duty-workspace` | B002 → 候选树 `2cf7b99` | 同批更新 `app/api/services/analysis_attachment.py` 和 `app/tools/lot_commonality/service.py`。用员工会话在同步和流式聊天中附带有效快照，检查摘要正常、失效后禁止送入模型。单独回退时恢复上一候选的这两个文件。 | 无配置或库表变更，待现场安装 |
| `feat/pe-ee-duty-workspace` | B002 → 候选树 `05421dd` | 停服并备份受影响文件，按 DIFF 更新。开班检查留空返回来源不可用；演示环境设 FAB_DUTY_CHECKLIST_SOURCE=demo；正式使用时设置受信读取器名称。核对页面、历史引用与聊天的数据范围，以及无模型无计划时零业务查询。回退时按第四批、第三批逆序还原，恢复原配置。 | 无新包或表，待现场安装。[开发验收](reports/duty-runtime-cleanup.md) |
| `feat/pe-ee-duty-workspace` | B002 → 开班清理源码提交 `3f4b72711216bc6b0dcfe6b46a0c203a32580152` | 当时累计 121 个文件，新增 27、修改 94。开班无来源时明确不可用，无模型且无计划时不查总览。 | 两端各 110 项定向通过，另有离线包及 Windows 开班页面验收。现场仍为 B002 |
| `feat/pe-ee-duty-workspace` | B002 → 候选树 `76a1fff` | 在前一候选树上更新 28 个交付路径，统一制程能力和设备状态统计，需前后端配套。 | 无新增依赖或表，待现场安装。[开发验收](reports/fab-p0-1-metrics.md) |
| `feat/pe-ee-duty-workspace` | B002 → 源码提交 `b346227` | 182 个累计交付文件。含前述候选内容及本次路由修正、总览按需加载。 | [本地复验](reports/fab-p0-1-metrics.md#5-2026-12-14-同步前复验)，现场待安装 |
| `feat/pe-ee-duty-workspace` | B002 → 源码 `d1e9c698`，交付树 `5ca327e7` | 237 个累计交付文件，含本轮知识、图片与交接 | [离线复验](reports/duty-knowledge-and-handover.md)，未现场安装 |

第一次使用时，在公司侧留一份记录：已装源码版本、已装前端版本、操作系统、原启动方式和实例 ID。前后端可以分开更新，要分别记版本。若现有部署未记录提交号，先用原交付单或与旧版导出文件的比较确认基线；界面相似不能证明版本相同。使用更老版本、其他分支或现场改过的文件时，应先从对应旧版本重新核对差异。

## 2026-12-14 · 值班助手同步与路由复验

源码版本 `b346227213c51e9023be6285a3afc0023e6eeef7`。当时的累计补丁从 B002 直接生成，重放后的交付树为 `a3963b35f72996bc3bd1d1ba42baca1e08d7d805`。交付树只叠加运行及发布所需文件，开发端提交还包含文档和测试。相对 12 月 12 日的 `76a1fff`，累计清单里的 5 个文件有变化，文件总数不变。没有新增依赖、配置或数据迁移。

1. 从 B002 更新需先阅读前面各批的配置和备份要求，再按本次累计清单成套更新。若已经逐项核实某个测试实例与 `76a1fff` 一致，只需更新 `app/core/manufacturing_directory.py`、`app/intent_runtime/routing.py`、`app/intent_runtime/rules.py`、`frontend/static/app/bootstrap.js`、`frontend/static/app/layout/controller.js` 及相应离线制品。保持模型配置和数据原样。
2. 重启并刷新浏览器。用获准范围对比「分析最近一周晶圆电测设备运行情况」和「分析最近一周 wafer probe 设备运行情况」，两者都应识别 CP，显式报警仍按设备故障处理。从 Lot 分析页带入助手追问依据，复核原引用。直接打开报表、资料或共性分析应不预取总览，切到总览后再请求。
3. 发现授权、路由或页面异常时停服，按更新前备份配套恢复前后端及所用制品，核对原实例与权限。现场完成验收后另行登记基线，不能由开发端推送推定安装。

## 2026-12-12 · FAB-P0-1 指标与展示

本阶段无新包、配置项、数据库表或数据迁移。上次候选 `91a3eec` 与本次候选均为开发端 Git 树。若从 B002 首次更新，请按根目录 [DIFF](../DIFF) 的累计清单处理此前各批次的配置与备份要求，不能只复制本阶段的 28 个路径。

1. 停服并备份本次涉及的应用文件、前端、模块清单及原有发布包。按清单成套替换，核对新增的 `app/tools/equipment_health/state_intervals.py`。使用独立模块的环境同步换用本次重建验收过的包。沿用原实例、模型库、Qwen 配置和凭据。不得在现场生成或覆盖生产数据。
2. 按原方式启动并刷新页面。选择获准的同一机台和同一完整周，核对制程能力页、聊天和周趋势各组的产品、量测、配方、单位、规格、样本和 Cpk。设备页核对报警与停机分列，腔分钟不能作整机分钟。无状态资料时确认显示未知。合成样本的精确预期仅供[离线对照](reports/fab-p0-1-metrics.md)。
3. 发现混组、单位混用、范围变化或包缺件时暂停相关展示。停服还原同一备份的前后端、清单和发布包，仅对原备份中不存在且本批新增的文件撤回新增。按原方式启动并复核。保留历史会话及业务库，原版已知口径问题未解决前暂停使用受影响的指标。

## 2026-12-09 · 本地模型 API Format 与聊天上下文

1. 停止原实例，备份发布目录、原模型运行库、本地模型登记文件和凭据文件。按根目录 DIFF 的清单配套更新后端及前端，继续使用原实例启动。此次沿用已有数据库结构、Python 和 Node 包。按模块交付时一并升级模型传输包至 `1.4.0`。
2. 在「管理端 → 模型目录」核对原 Qwen 的编号、端点、发布状态、思考参数、可选档位和工程师已选模型。旧登记自动使用 OpenAI Chat Completions。沿用原连接及凭据即可，无需重新录入。已部署的模型只在需要时编辑能力。
3. 接入另一台服务时，从「发布模型」选择「自定义 / 内网服务」，填写对方提供的模型标识、API 地址和 **API Format**。管理页显示实际协议路径。填写服务为单次请求分配的部署窗口，标称上限另填。新原生格式只读取该模型自己的凭据。Ollama 原生服务支持免密，网关要求鉴权时为此模型配置相应凭据。
   勾选「开放给工程师的档位」，再从已开放项中选择「默认思考档位」。在工程师视图预览中临时选择某档并展开请求预览，核对字段、值和类型。预览的选择不会修改默认值。Ollama 可主动读取 /api/show；服务未返回能力信息时由管理员核对部署说明。高级 JSON 接收能力声明，例如 `{"values":["low","medium","high"],"default":"medium"}`。该 default 是服务默认值，工程师默认进入哪一档由表单另行设置。布尔开关用 JSON 的 true、false。旧 Qwen 登记沿用原连接及能力字段。
   此次更新需配套更新前端和后端，并重启原实例。保存能力才会更新该模型的登记，读取、预览和导入均为编辑草稿。回退应恢复同版程序与升级前备份的模型登记，避免旧程序误读新声明。
4. 使用「兼容性探针」核对真实服务的流、函数调用和结构化上下文。该按钮会发起实际请求，请在现场授权的服务上使用。由工程师选择模型并发一条需要模型的问题，悬停、聚焦或点按发送按钮左侧的圆环，核对模型服务回报的输入量。未回报时显示估算，窗口未配时没有百分比。保存新窗口或切换模型后，上一配置的读数应清除。服务端部署窗口仍由该服务运营者设置。
5. 回退时停服，恢复同版前后端和原实例中的模型登记配置。更新后新增的原生格式模型只供新版本使用。恢复原工程师首选模型后检查历史会话，继续使用此前备份的持久路径。现场实际验收后再登记新的内网基线。

四种格式的路径、用量口径、限制、双平台验收命令和截图见[模型 API 与圆环验收记录](reports/model-api-format-and-context-ring.md)。部署窗口裁剪的原验收见[上下文窗口记录](reports/model-context-window.md)。

## 2026-12-01 · 值班工作区与管理端改版

**适用条件**　后端和现有前端以 `e1650f7` 为基线，目标前端为 `2148281`。本批改为浅色布局，重做导航、图标和反馈控件。两个提交间共变更 19 个文件，其中 12 个前端运行文件、3 个浏览器测试和 4 张测试截图。运行文件全部为修改，本批无新增、重命名或删除项。沿用现有 Python 环境、后端 API、数据库和本地 Qwen 设置，无需安装依赖、执行数据库迁移或构建前端。

### 需要带哪些文件

下面所有路径均相对于 `frontend/static/`。手工合并现场定制时，逐项对照目标文件；HTML 内定义了 SVG 图标，JavaScript 使用这些图标及页面元素，须配套更新。

| 文件 | 改动位置或可见效果 |
| --- | --- |
| `index.html` | 用户端页面结构、侧栏导航和图标定义 |
| `styles.css` | 用户端颜色、间距、布局和控件样式 |
| `admin.html` | 后台页面结构、图标和注册按钮的文字节点 |
| `admin.css` | 后台布局、表格和表单样式 |
| `admin.js` | 报表目录树的文件夹按钮 |
| `capabilities.js` | 后台 Tool / Skill 注册按钮的文字更新 |
| `app/chat/presenter.js` | 消息标签、复制回答与复制成功反馈 |
| `app/core/toast.js` | 通知的关闭按钮 |
| `app/dashboard/controller.js` | 总览页良率图的配色、字体和绘制间距 |
| `app/knowledge/controller.js` | 知识资料页的交互控件 |
| `app/sessions/controller.js` | 历史会话列表的操作控件 |
| `app/shift/controller.js` | 打开基础报表、跳转关联 SOP 的控件 |

### 开发端准备文件

在开发机的仓库根目录执行。第一条列出精确差异；第二条从目标提交导出**完整的前端目录**，方便公司侧直接切换。压缩包保留 `frontend/static/…` 层级，只包含该提交跟踪的前端文件。

```bash
git diff --name-status --find-renames e1650f7 2148281 -- frontend/
git archive --format=zip --output=../fab-frontend-2148281.zip 2148281 -- frontend/
```

如果现场有自行维护的页面，可另带逐行差异，在旧版目录的副本中对照合并，保留现场定制。源码差异可用普通文本编辑器查看。

```bash
git diff --output=../fab-frontend-e1650f7-to-2148281.patch e1650f7 2148281 -- frontend/
```

### 公司 Windows 电脑更新

1. 在原服务运行时记下启动命令、端口、`FAB_FRONTEND_DIR` 原值（包括未设置的情况）和 Python 环境。打开 `/api/health`，在现场保存 `instance.id`、`instance.root` 和 `instance.source_root`。记录一个已有会话或熟悉的报表，供更新后核对。
2. 将 ZIP 解压到一个新的版本目录，保留原前端。以下用 `D:\FAB\releases\2148281` 举例。先确认两个页面都存在。

   ```powershell
   Expand-Archive -LiteralPath .\fab-frontend-2148281.zip -DestinationPath 'D:\FAB\releases\2148281'
   Test-Path 'D:\FAB\releases\2148281\frontend\static\index.html'
   Test-Path 'D:\FAB\releases\2148281\frontend\static\admin.html'
   ```

3. 两项检查均返回 `True` 后停止原服务。在**原后端目录、原启动环境**中，将 `FAB_FRONTEND_DIR` 指向新解压的 `frontend` 目录，随后按原命令重启。路径指向包含 `static` 的上一级。手动运行时可在同一个 PowerShell 窗口设置；由 Windows 服务或计划任务运行时，将变量写入实际启动进程使用的配置。

   ```powershell
   $env:FAB_FRONTEND_DIR = 'D:\FAB\releases\2148281\frontend'
   ```

   **沿用原实例。** 通过 `run.bat` 或 `run.py` 启动时，复用第 1 步的实例 ID 和实例目录（`FAB_INSTANCE_ID`、`FAB_INSTANCE_ROOT`）。尤其在无 Git 的部署中，缺省启动可能生成新实例，表现为历史会话或模型目录突然为空。仅更新前端时，原有源码快照可以继续作为后端运行，前端从显式指定的目录加载。直接运行 Uvicorn 的现场沿用原数据路径和启动参数。
4. 用原地址打开用户端和 `/admin`，按 `Ctrl+F5` 刷新。完成下表检查后，在公司侧记录目标前端版本、日期、操作人和结果。Linux / WSL 使用相同的目录结构，通过 `export FAB_FRONTEND_DIR='/实际路径/frontend'` 配置原启动进程。

| 验收项 | 通过条件 |
| --- | --- |
| 实例连续性 | `/api/health` 的实例 ID 和实例根目录与更新前一致，原有会话或报表仍可见 |
| 工程师工作区 | 用户端显示浅色工作区；切换基础报表、相关性分析和 SOP&历史case，再后退，页面与导航一致 |
| 助手与资料 | 打开一条已有回答，复制后出现“已复制”；打开已有资料，检查原有链接或关联 SOP |
| 管理端 | `/admin` 可打开，报表目录可浏览，能看到“新增报表”；工具与技能注册按钮的文字、图标正常；原本地 Qwen 模型条目仍可见 |

**回退。** 停止该服务，把 `FAB_FRONTEND_DIR` 恢复为原值。若原来未设置，在设置它的同一位置移除；手动 PowerShell 可用 `Remove-Item Env:FAB_FRONTEND_DIR -ErrorAction SilentlyContinue`。用原实例重启并刷新，复核原页面和历史会话。本批回退只切换前端目录，无需恢复数据库。

## 2026-12-05 · Tool 和 Skill 的结果预览与回读

**工程师会看到的变化。** 大结果优先展示完整记录或段落。对象中包含多个明细集合时，预览分别给出各集合的已展示数和本次返回数。多份结果合计超限时也会缩减明细，保留各来源、错误与保存状态。聊天中可区分卸载成功、管理员关闭、保存失败及来源还有下一页。查看已保存结果读取当时的快照；需要当前值时重新执行业务查询。

本批的历史目标源码提交为 `09beaa64c6cd62218ddbab86d67d5d5947831691`，当时的累计差异为 11 个运行文件，已从 B002 在临时 Git 索引复核路径、内容与模式。当前累计补丁已包含下一批 P1 改动。[当前 DIFF](../DIFF)

### 开发端导出

在含有基线和目标提交的开发机仓库中用 WSL Bash 执行。以下命令从实际源码提交导出本批 11 个运行文件。交付时保存 ZIP、DIFF 和手册的同批副本。

```bash
base=2148281fc7134cfbab5a5cabd39ccfa42fcf2a2f
target=09beaa64c6cd62218ddbab86d67d5d5947831691
git cat-file -e "$target^{commit}" || exit 1
mapfile -t files < <(git diff --name-only "$base" "$target" -- app frontend)
(( ${#files[@]} > 0 )) || exit 1
git archive --format=zip --output="../fab-runtime-${base}-to-${target:0:12}.zip" "$target" -- "${files[@]}"
```

### 现场安装与回退

1. 记录当前服务的启动命令、Python 环境、端口、实例 ID、实例根目录、实际源码及前端目录。记下一个已有会话，并核对后台当前的卸载开关。沿用现场原有的模型配置、报表目录、资料目录和数据库位置。
2. 在原版完整应用的副本上按 ZIP 的相对路径覆盖本批文件。仅有增量 ZIP 无法独立启动。现场定制过的文件先用 DIFF 合并。已有数据库、凭据与上传资料由原实例提供。本批无依赖安装、环境变量新增或数据库迁移。
3. 停止原进程，使用同一实例及已有 Python 环境启动候选目录。原来用 `run.py` 的部署，在原命令中指向候选目录的 `run.py`，使用 `--source-mode worktree`，显式沿用原 `FAB_INSTANCE_ID` 和 `FAB_INSTANCE_ROOT`。若已设置 `FAB_FRONTEND_DIR`，指向配套更新后的前端。原来直接用 Uvicorn 的部署，从候选目录沿用原命令和状态路径启动。刷新浏览器，确认 `/api/health` 的实例及源码路径。
4. 选择获准使用的报警查询或 Skill。核对预览覆盖数、来源和查询范围，打开「查看已保存结果」并翻页，用原查询结果核对一条明细。恢复同一会话后再看旧结果。测试关闭或删除时使用测试实例和专用测试会话，记录原开关，结束后恢复。关闭时应出现明确的截断提醒；删除测试会话后原快照应无法读取。
5. 回退时停止候选进程，恢复原源码目录、前端目录、实例参数与启动方式，重启后核对已有会话、报表和本地模型目录。库结构与快照分页格式沿用原版，回退无需覆盖运行库。现场验证通过后登记版本和日期，再推进 DIFF 的内网基线。

### 开发端验证记录

| 验证范围 | Windows 原生 / WSL 结果 |
| --- | --- |
| 最终定向 Python 集合，含未登记工具、Ready、Loop、Typed/Skill、会话删除、越权、容量和失败处理 | Python 3.13.5 运行 150 项，149 通过、1 跳过（无建符号链接权限）；Python 3.11.15 运行 150 项，全部通过 |
| Lot 共性分析聊天，真实 HTTP 路径与本地模型协议夹具 | 各 4 项通过。Windows 首轮本机模型夹具未收到请求，1 失败、3 错误；为测试进程设置回环地址 `NO_PROXY` 后通过 |
| 光刻 Skill 独立切片、仓库外安装 Tool 与 Skill | 两端各 2 项通过 |
| Chromium 后台开关、覆盖数、历史快照和分页 | 两端各 2 项通过。WSL 首次测试端口被占用，改用空闲端口后通过 |
| 扩展依赖契约检查 `tests.test_runtime_dependency_types` | 两端各 16 项中均有 2 失败、1 错误。原提交 `2148281` 导出树用相同解释器复现相同三项，涉及旧字段数 58 与现有 55、旧字段 `validate_evidence`。另有一个与本批直接相关的 Loop 测试曾误入 Ready，已修正测试夹具并在两端验证真实回读 |

Windows 使用 `.venv-win/Scripts/python.exe`，WSL 使用 `.venv-linux/bin/python`。复核核心集合的命令如下，系统模块单独启进程以隔离数据库和本地协议夹具。

```text
python -m unittest tests.test_result_access_runtime tests.test_result_read_tool tests.test_session_result_lifecycle tests.test_tool_result_store tests.test_evidence_truncation tests.test_lot_commonality_view tests.test_litho_cpk_skill tests.test_knowledge_decision tests.test_tool_result_bridge tests.test_agent_synthesis_boundaries tests.test_ready_dispatcher tests.test_loop_dispatcher tests.test_skill_agent_assembly
python -m unittest tests.system.test_lot_commonality_chat
python -m unittest tests.test_litho_cpk_portable tests.test_module_release_install.ModuleReleaseInstallTests.test_delivery_copy_installs_real_tools_and_skill_in_isolated_venv
node node_modules/@playwright/test/cli.js test tests/e2e/tool-result-access.spec.js
```

本次未运行稳定版本完整质量门。公司 Qwen 的实际 token 用量、MES 的查询覆盖及现场并发性能待内网验证。

## 2026-12-06 · P1 工号登录与主部门

目标源码为 `ea5e043be4d7c22ef830ba58483eea0a69cd3326`。与 B002 直接比较的 31 个交付文件包括上批的 11 个文件，以及本批涉及的 13 个后端文件、5 个前端文件、`.env.example` 和 `README.md`。已将累计补丁应用到载入 B002 的临时 Git 索引，并与目标提交核对全部交付路径的内容与模式。开发端不推进现场基线。

1. 在开发机从目标提交导出本批文件，保持相对目录。以下命令适用于本次没有删除、重命名的清单。同步提供本手册、根目录 `DIFF` 及[试用与验收说明](reports/duty-employee-login-p1.md)。

   ```bash
   base=2148281fc7134cfbab5a5cabd39ccfa42fcf2a2f
   target=ea5e043be4d7c22ef830ba58483eea0a69cd3326
   mapfile -t files < <(git diff --name-only "$base" "$target" -- app frontend .env.example README.md)
   (( ${#files[@]} == 31 )) || exit 1
   git archive --format=zip --output="../fab-B002-to-ea5e043.zip" "$target" -- "${files[@]}"
   ```

2. 现场沿用现有 Python 环境和静态前端。Python、Node 包及依赖锁无变化，P1 运行无需 Oracle 驱动。停服后备份当前运行库、启动参数和原前后端文件，将候选放入独立版本目录。`.env.example` 是模板，现场继续使用自己的环境文件、数据库路径、报表设置和本地 Qwen 配置。原实例采用固定快照的，启动时选择新版本目录，并核对 `FAB_FRONTEND_DIR` 指向配套前端。
3. 现有部署默认 `FAB_EMPLOYEE_LOGIN_MODE=off`。应用启动时为实例运行数据库增加 `employee_login_sessions` 表和一个索引，已有聊天和模型配置继续使用原表，模拟人员清单只在内存中查询。仅在独立回环实例试用 `local_mock`，用临时测试密码和合成工号验证。公司用户正式登录等待 P5 联调。
4. 用 `MOCK006` 登录看到 ET，换 `MOCK011` 看到 WET。用 `MOCK014` 应看到部门未开放。退出登录后，直接访问 `/api/auth/me` 应返回 401。两端开发验收各通过 Python 59 项、受信身份系统回归 1 项、Node 13 项和 Chromium 8 项，另实测 `run.py` 实例启动。命令及早期失败见[P1 验收记录](reports/duty-employee-login-p1.md)。
5. 回退时停止候选进程，恢复原前后端版本、实例和身份配置。既有版本可以继续读取原运行表，附加的登录表可留存。回退后复核原身份入口、已有对话及模型目录。现场确认安装版本、日期及验收范围后再登记新基线。

## 2026-12-06 · P2 个人管理员与跨部门支援

**交付源码**　`935dc7e65308cfd3f06fcf298ac0aff3c81b2cfb`。根目录 [DIFF](../DIFF) 的补丁从 B002 直接生成，已在装入 B002 的临时 Git 索引中应用，并与目标源码逐文件核对内容与模式。Python、Node/npm、锁文件与离线组件均无变动。

1. 在开发机的 WSL 从源码提交导出累计 43 个文件，另附本手册、`DIFF`、[P1 启动说明](reports/duty-employee-login-p1.md)和[P2 验收记录](reports/duty-employee-permissions-p2.md)。保留相对路径。本次无删除或重命名。

   ```bash
   base=2148281fc7134cfbab5a5cabd39ccfa42fcf2a2f
   target=935dc7e65308cfd3f06fcf298ac0aff3c81b2cfb
   mapfile -t files < <(git diff --name-only "$base" "$target" -- app frontend .env.example README.md)
   (( ${#files[@]} == 43 )) || exit 1
   git archive --format=zip --output="../fab-B002-to-935dc7e.zip" "$target" -- "${files[@]}"
   ```

2. 在现场原版本的副本上按路径覆盖文件。在停服状态备份运行状态库、能力注册库、报表目录 JSON、共享资料目录及其数据库。沿用现场独立的模型与凭据路径、Qwen 设置、实例 ID 和本地配置。对照 `.env.example` 合并所需配置。启动时指定本批固定源码目录，用 `run.py --source-mode worktree` 载入前后端。
3. 登录模式默认 `off`。本地演练在独立回环实例启用 `local_mock`，向进程提供临时模拟密码并设置 `FAB_INITIAL_SUPER_ADMIN_ID_NO=MOCK001`。P2 的三张新增人员授权表与 P1 登录表位于实例的应用 SQLite。能力库、共享资料库仅在个人管理员变更资源权限时写入资源审计。报表目录在同一 JSON 保存对应的 `access_audit`。公司正式账号及 Oracle 联调由 P5 验收。
4. 分别用三个独立浏览器会话登录 MOCK001、MOCK003、MOCK006。MOCK001 任命 MOCK003 为普通管理员，缩至 WET。后者为 ET 的 MOCK006 授予 WET 支援，核对「我的权限」、撤销记录和原登录会话的拒绝。公司侧需单独记录安装日期和结果。开发端已在仓库外从目标提交导出运行文件，用 Windows 与 WSL 原生 `run.py` 分别验证首次管理员登录、授予、撤销和员工访问管理接口返回 403。
5. 如需回退，先停止新版本并留存本次运行及审计数据，再切换旧前后端、实例参数和原身份入口。旧版报表读取器严格校验 JSON 字段。若新版本已保存权限更改，使用升级前的报表目录备份，或在副本中仅移除顶层 `access_audit` 并核对每个文件夹现行开放范围后交给旧版。SQLite 附加表可留存。重新开放访问前核对旧版本能保障的权限范围，复查原模型与资料入口。现场验收后再登记新的内网基线。

## 2026-12-06 · P3 对话持续授权与恢复

交付源码为 `73b7efad35d48be526eca6bbf5b751193293afaa`。从已登记的 B002 到该源码有 68 个累计交付文件，17 个新增、51 个修改，删除和重命名均为零。已把根目录 [DIFF](../DIFF) 的逐行补丁应用到 B002 临时 Git 索引，并与目标版本核对全部交付路径。P3 使用既有消息与结果表的 JSON 字段；不需要安装新包、执行数据回填或新增身份设置。[本地验收记录](reports/duty-conversation-access-p3.md)

1. 开发端在 WSL 用以下命令从固定版本导出累计文件，保留应用、前端及 Skill 包目录。随包另附本手册、`DIFF` 和 P3 验收记录。现场人员按路径覆盖即可。

   ```bash
   base=2148281fc7134cfbab5a5cabd39ccfa42fcf2a2f
   target=73b7efad35d48be526eca6bbf5b751193293afaa
   mapfile -t files < <(git diff --name-only "$base" "$target" -- app frontend .env.example README.md)
   (( ${#files[@]} == 68 )) || exit 1
   git archive --format=zip --output="../fab-B002-to-73b7efa.zip" "$target" -- "${files[@]}"
   ```

2. 停服后备份运行状态库、Tool 结果库及 P2 条目列出的权限与资源文件。在现场原版本的副本上覆盖累计文件，保留配置、实例 ID、数据库位置、现场 Qwen 和凭据。分别核对后端与 `frontend/` 指向配套版本。使用部署时的解释器从候选目录执行 `run.py --source-mode worktree`。原有员工登录开关默认 `off`；模拟试用只在独立回环实例启用 `local_mock`，按 P1/P2 说明向进程提供模拟密码和初始管理员工号。
3. 使用两个浏览器会话。MOCK001 为主部门 ET 的 MOCK006 开通 WET 支援。MOCK006 在一条对话只查 ET，在另一条先查 ET 再查 WET 昨晚的报警，确认同一时间窗中分别有 1、2 条记录。撤销 WET 后，返回混合对话可见 ET 记录和受限占位，输入区解释缺少的部门。ET 对话仍可继续。重新授予 WET 后回到原页面，原登录可继续同批追问。旧记录若无法还原其权限依据，会保留为只读。现场正式部门来源、公司登录和适用范围由 P5 单独验证。
4. 开发端将上述源码的完整运行树导出到仓库外的临时目录，在 Windows 和 WSL 分别用原生解释器从 `run.py` 启动。通过实际 HTTP 会话验证支援、部门取数、混合历史遮蔽、发送被拒和重新授权后的追问。待现场确认安装版本与范围后再登记下一内网基线。
5. 回退前停服，另行留存升级期间的对话和结果。切回原前后端和原配置，在隔离副本上用同一备份时间点的状态库、结果库及权限资源核对旧入口、模型目录和历史。旧版员工聊天缺少 P3 的逐条遮蔽和写入限制；回退时关闭员工试用入口，避免旧版重新公开已经收回权限的历史。确认保留新增数据的方式与访问范围后再开放服务。

## 2026-12-06 · P4 Tool/Skill 部门目录与发布

交付源码为 `d728568a797b4df3445e363f8d93800b5ae26e7b`。从现场基线 B002 直接比较，共计 72 个交付文件，新增 21 个、修改 51 个。本批新增两个后端模块和卡片 JS/CSS，其余应用源码与前端改动并入原文件的累计补丁。Python、Node/npm、锁文件和离线安装组件均无变更。具体入口和行为见[P4 验收](reports/duty-capability-cards-p4.md)。

1. 在开发端用 WSL Git 导出 B002 到目标的累计文件，附本手册和根目录 [DIFF](../DIFF)。以下命令从仓库根目录执行，归档内部保留相对路径。

   ```bash
   base=2148281fc7134cfbab5a5cabd39ccfa42fcf2a2f
   target=d728568a797b4df3445e363f8d93800b5ae26e7b
   mapfile -d '' files < <(git diff --name-only -z "$base" "$target" -- app frontend knowledge cases display_mock_data run.py run.sh run.bat .env.example README.md requirements.txt requirements-test.txt package.json package-lock.json)
   git archive --format=zip --output="../fab-B002-to-d728568.zip" "$target" -- "${files[@]}"
   ```

2. 内网停服并备份原发布目录、实例状态和现场配置。从 B002 直接升级时，一并执行本手册 P1～P3 对登录、个人管理员及会话权限的配置核对。登记信息使用实例内原有的 `capability_directory.db`。P4 首次导入时创建 `skill_import_drafts` 和 `skill_import_versions`，第一次发布才写同目录的 `skill-packages/<发布标识>/<技能标识>/`。已有登记继续从原库读取。使用过 P4 的实例，停服后将整个能力库、其 SQLite 伴随文件（如有）、`skill-packages/` 作为一组备份，保留既有会话库、模型配置和凭据位置。
3. 在 B002 发布目录的副本覆盖累计归档，核对前后端使用同一目标版。以原实例配置从固定发布目录运行 `python run.py --source-mode worktree`，Windows 可用 `run.bat --source-mode worktree`，Linux 可用 `./run.sh --source-mode worktree`。浏览器重新加载后，在「所有功能 → 工具与技能」检查主部门、通用、支援期限和去重。管理员在「工具与技能」预览目标部门并登记可信 Tool，试导入一份标准 MD 或 ZIP，先取消一次，再用指定范围发布。分别检查获准员工可读、其他部门不可读；可执行技能缺依赖时应拒绝，补齐后应返回该部门的数据与来源。
4. 回退时停服，将上一版应用与前端一起恢复，并成套还原相同时点的能力库、发布目录及相应实例状态。另存升级期间新增的技能、授权与会话记录，以便经权限复核后恢复。恢复旧版本对外服务前，按 P3 回退说明检查敏感历史的可见性。公司端实际安装和授权验收完成后，另行登记现场版本。

开发端在临时 Git 索引从 B002 应用逐行补丁，再对照目标源码树的内容与模式。分别用原生 Windows 和 WSL 在仓库外启动该源码的导出目录，验收登录、卡片资源、草稿发布、ET/WET 隔离与使用受控报警技能。现场基线仍为 B002。

## 2026-12-06 · Tool/Skill 卡片尺寸与 Qwen 配置保留

本批源码为 `e6ad9ed9843ddc5fb9b0774734adaab2865013f5`。与上一批 P4 目标 `d728568` 相比，运行文件只改了 `frontend/static/capability-cards.css`、`frontend/static/capability-cards.js` 和 `frontend/static/styles.css`。现场基线 B002 跨过了前面几个阶段，完整更新仍涉及 72 个文件。开发端已按 B002 直接生成并复核累计补丁。依赖、锁文件与离线组件没有新增或升级。[累计差异](../DIFF)

1. 从 B002 更新时，按上一节的归档步骤使用本批完整目标提交号。将 72 个累计文件按原相对路径覆盖到发布目录的副本，并执行前面 P1～P4 对实例备份和启动的要求。若待更新的副本已经核实在 `d728568`，可以只覆盖上述三个前端文件。
2. 升级前在现场保管目录记录已发布模型的编号、能力与各用户可用的选项。停服后保留原模型运行库、`FAB_LOCAL_MODELS_PATH` 指向的文件和原凭据路径。本机预览使用的登记与数据不随源码分发。启动后，管理员进入「模型目录 → 编辑能力」，按现场原登记逐项比对。工程师在模型选择器核对自己的模型和思考档位。若条目缺失，先核对实际运行库和配置文件位置，再按原登记恢复指定模型。[本地模型说明](local-qwen3.md)
3. 刷新管理端目录、部门预览和工程师「工具与技能」。筛选单个条目，打开 Tool 接口或 Skill 指引，滚动长描述到底，确认卡片等大、按钮可见、内容可读。开发端已在 Windows 和 WSL 验收，内网安装与公司模型推理待现场核验。[定向验收](reports/duty-capability-cards-p4.md)
4. 从上一批 P4 更新的实例，回退时恢复上版三个前端文件，刷新浏览器后核对目录。直接从 B002 更新的实例按上一节的完整回退步骤恢复匹配版本的发布目录及实例备份。

## 2026-12-06 · 全公司实名超级管理员与累计交付复核

本批目标源码为 `3faedccee073497598884a1da256004e4bc90395`。相对上一批 `e6ad9ed`，修改了 12 个应用、界面和发布说明文件。整批从 B002 直接比较，共有 76 个交付文件，新增 21 个、修改 55 个。Python、Node/npm 包及 MOD-024 的环境锁无变化。本批任命功能沿用已有权限表、会话表和配置项。[累计差异](../DIFF)

**交付范围。** 逐项检查 B002 到目标源码的 104 个实际变动路径，72 个属于应用、前端、配置模板和 README。此前的累计清单还缺少用于在内网重建模块包的 `scripts/module_release.py`、`evaluations/mod_003_boundaries_v1.json` 和 `evaluations/mod_024_release_v1.json`。这三项共同决定包内文件及 Skill 资源的归属。本次一并列入仓库交付约定 `AGENTS.md`。其余 28 个属于开发文档、测试、测试服务启动脚本和交接记录。现场随附本手册，按操作需要另附[员工权限验收说明](reports/duty-employee-permissions-p2.md)、[模块交付说明](module-portability.md)及[本地模型说明](local-qwen3.md)。

1. 开发端在仓库根目录导出以下累计文件，现场从 B002 升级时按原相对路径覆盖发布目录副本。使用原实例运行库、Qwen 模型与凭据路径。仅装应用时使用上述 72 个文件，构建模块包的仓库另同步三项构建输入，保留随仓交付约定。独立模块重建仍使用 B002 项目已有的构建入口和其他未改输入。

   ```bash
   base=2148281fc7134cfbab5a5cabd39ccfa42fcf2a2f
   target=3faedccee073497598884a1da256004e4bc90395
   paths=(app frontend knowledge cases display_mock_data run.py run.sh run.bat .env.example README.md requirements.txt requirements-test.txt package.json package-lock.json AGENTS.md scripts/module_release.py evaluations/mod_003_boundaries_v1.json evaluations/mod_024_release_v1.json)
   mapfile -d '' files < <(git diff --name-only -z --find-renames "$base" "$target" -- "${paths[@]}")
   git archive --format=zip --output=../fab-B002-to-3faedcc.zip "$target" -- "${files[@]}"
   ```

2. 在新租户设置 `FAB_INITIAL_SUPER_ADMIN_ID_NO` 为部署维护者选定的负责人工号。已设超级管理员的实例，由现任人员在「人员与权限」按工号任命。新负责人仍用本人账密，须从人员表得到唯一有效主部门。本地可验证 MFG 的 `MOCK014` 获任后登录、IT 的 `MOCK018` 接手、另一 MFG 工号 `MOCK017` 继续被拒绝。检查原负责人的后续请求及角色变更审计。正式账号与 Oracle 接入由 P5 现场确认。
3. 开发端已在临时 Git 索引从 B002 应用补丁。逐行差异、76 个归档成员的内容和 Git 文件模式均与目标源码相符。分别在 Windows 与 WSL 的仓库外目录，用补丁重建的源码构建并验证 MOD-024 的 5 个包、334 个成员，同时复核了任免代码与 ET/WET Skill 的真实归属。现场如需模块重建，按模块交付说明执行构建和验收。
4. 回退到仅允许七个业务部门登录的旧版前，先在新版确认至少一位来自开放部门的实名超级管理员能够登录。记录角色与支援变更，停服后按对应旧版恢复同一时点的实例与源码备份，再验收后台和模型目录。现场仍以 B002 登记，实际安装和验收后按手册推进基线。

## 2026-12-07 · Tool 接口详情

工作树起点为 `98e5c08e34bbf7d1f4dd15724849075e42a09f24`。本次累计补丁的目标是本地候选源码树 `d0d53d62c8607684243cee883e29cd303f656ed5`。形成源码提交时按上方规则核对交付文件并登记提交号。[累计差异](../DIFF)

1. 已安装 `3faedcc` 的实例只需从候选树取出 `frontend/static/` 下的 `admin.html`、`capabilities.js`、`capability-cards.js` 和 `capability-cards.css`，一起替换到当前服务实际使用的前端目录。直接从 B002 更新时使用累计清单的全部适用文件。包依赖、数据结构与配置均无变化。
2. 刷新浏览器，在「工具与技能」打开 `get_equipment_health` 的「查看接口」。可在窗口内滚动到 `annotations`，按 Esc 返回原卡片。另打开登记窗口核对「查看接口」以及独立显示的 Skill 依赖。[定向验收](reports/duty-capability-cards-p4.md)
3. 单独回退这一批时，将上述四个文件一起恢复到 `3faedcc` 并刷新浏览器。沿用现场实例、权限数据和模型配置。

## 后续批次如何维护

交付前先从固定基线运行全树 `git diff --name-status --find-renames`，按实际用途审阅全部变动路径，核对模块构建器读取的清单和交付约定，然后用所选路径生成补丁。在更新记录中追加一行，并写一条可独立执行的记录。按上方基线登记和现场验收情况刷新根目录 `DIFF`，历史交付条目保留当时的版本。仅开发文档或测试变动可注明“现场无需操作”。

| 每批填写 | 必须能回答的问题 |
| --- | --- |
| 版本与来源 | 哪个分支、哪个旧版本、哪个目标版本？哪些前后端版本需要一起升级？ |
| 变更清单 | 引用根目录 `DIFF` 的起止版本和运行文件变更。写明交付包的目录层级，以及需要现场保留或合并的定制文件。 |
| 配置、依赖、数据 | 是否改变环境变量、离线依赖、存储结构或用户数据？若涉及迁移，给出停服、备份、执行、成功判据和恢复顺序。依赖有变动时，标清 Windows/Linux、Python 版本及配套的离线安装材料。 |
| 生效与回退 | 哪个服务要重启，应该加载哪个目录？无 Git 环境复用旧实例的默认快照可能继续运行旧源码；后端更新须写明如何选中新源码并沿用旧状态。若采用 `--source-mode worktree`，目录应是本批交付的固定版本。 |
| 验收证据 | 分开记开发端已验证的命令与结果、公司侧需人工确认的页面或数据、现场实际结果。失败时写清回退到哪个版本及是否需要恢复数据。 |

内网的 `.env`、模型凭据、Qwen 配置、数据库、共享上传与报表目录配置由现场保管。整应用换目录时应逐项核对原路径；例如报表目录和共享资料默认跟随后端项目根目录，单独指定实例目录不足以覆盖这两项。[启动与路径说明](../README.md) · [独立模块交付说明](module-portability.md)

## 2026-12-08 · Tool 与 Skill 装配首批

本批在 `98e5c08` 上更新七个后端模块，位于 `app/bootstrap/`，分别为 `capability_catalog.py`、`default_coordinator_assembly.py`、`default_tool_assembly.py`、`duty_chat_skill.py`、`litho_cpk_workflow.py`、`skill_assembly.py`、`tool_definitions.py`。独立交付源码树为 `807bcf2b5b1b2f54884f6e09b3449acbea7f8bbe`。本批独立源码提交为 `50a193416e5e0005aaf0cd448caa182ce380769e`。开发端在另一份克隆中导出时，运行 `git log --all --fixed-strings --grep="fix(skills): bind duty workflows to registered tools" --format=%H` 定位本批源码提交。用 `git rev-parse <提交>:app` 核对 `45c745221b1bbf5137adc22475416542d9ccba02`，再以该提交号执行上方的 Git 归档命令。

1. 从 B002 更新时按根目录 DIFF 的清单导出适用文件，完整升级前停止服务并备份原实例。对已核实运行 `3faedcc` 的实例，仅升级本批可配套替换上述七个文件。已有 Tool/Skill 注册、员工权限、结果库、模型配置及本地 Qwen 继续使用原实例。此次无新增依赖、配置项或数据迁移。
2. 重新启动副本后，打开后台检查已登记 Skill 的依赖，打开工程师目录核对实际可见范围。用一条已授权的光刻 Cpk 诊断验证日期澄清与周趋势登记。普通只读 Skill 的演练使用随测试临时安装的工作流和冻结样本，按开发报告运行，现场目录无需增加这项能力。[双平台验收记录](reports/duty-chat-skill-execution.md)
3. 如需回退本批，在停服后将七个文件一起恢复到升级前的发布副本，并沿用其原实例配置。直接从 B002 整体升级时，按原版本恢复配套的发布目录和实例备份。请分别登记实际安装的源码版本、日期和现场验收范围。

## 2026-12-08 · 制造资产目录与部门查询

本批起点为 `50a1934`。交付源码树为 `14277f93402e7c89d4aa8057894dc74f308ff971`，应用目录树为 `16ed47e90bb36dc4b30ed383140fc7ddb9e171f9`。可用 `git log --all --fixed-strings --grep="resolve manufacturing assets from a trusted directory" --format=%H` 定位本地源码提交。依据根目录 DIFF 导出累计文件。现场实际安装版本沿用 B002。

1. 停服后备份现有发布目录与实例配置。沿用原模型库、Qwen 能力登记、身份、会话与结果库。本批使用既有 Python 依赖及数据库结构。若从 B002 整体升级，还需执行本手册此前各阶段的配置和备份步骤。
2. 由现场主数据负责人提供只读 UTF-8 JSON，核对机台、产品、制程和责任部门。将 `FAB_MANUFACTURING_DIRECTORY` 指向服务进程可读的绝对路径，例如 Windows 的 `D:\fab-config\manufacturing-directory.json` 或 Linux 的 `/etc/fab-agent/manufacturing-directory.json`。现场须自行确认 CLEAN/WET、EPI、CMP 的归属。目录样例和字段规则见[开发验收记录](reports/duty-manufacturing-directory.md)。默认配置下未核实范围的查询会请工程师确认。演练时可显式选 `demo` 或 `local_mock`，显式 `off` 可关闭目录。
3. 在部署副本中选取一台已核实归属的机台，分别用有权和无权账号发送同一条带日期的报警查询。核对前者的机台、日期、条数与来源，核对后者在调用数据源前收到拒绝。再试未登记机台、重名别名及缺失的目录文件，确认需要澄清。请登记实际使用的目录版本、授权账号范围与数据源验收结果。
4. 回退本批时停服，恢复升级前的发布目录和当时的配置。若只是目录登记有误，恢复先前经过核实的目录文件，再用同一组账号复核。基础报表、用户模型设置和现有结果数据库可沿用原实例备份。

## 2026-12-09 · Tool 卡片与个人权限卡

**适用版本**：从 B002 2148281fc7134cfbab5a5cabd39ccfa42fcf2a2f 累计升级。本批开发起点为 7173e6f3a5f39eaf48246c7c6caf8f5ed16ce2be；目标是未提交的候选树 388b4687f5b7f18834e110789b6302ae1d0a918f（app c28e558a3a1472a5bd591122911aeadd73164b4e，frontend 3b33b7757fd3faa02ddef03849270935550b57ea）。前后端需配套更新。已装部分模块或改过清单内文件，先逐路径核对并合并现场定制，不要直接覆盖。

1. **备份与覆盖**：停服，备份原发布目录、现场实例与 .env，保留数据库、认证、模型、上传、报表及 Skill 发布路径。将 ZIP 里的 files/ 内容按原目录层级叠加到独立的 B002 发布副本。新增 23、修改 77，无需删除或改名。DIFF 用于逐路径核对，B002-to-target.patch 供开发端 Git 重放；内网安装无需 Git。不要用 .env.example 覆盖 .env。
2. **配置与数据**：Python、Node/npm 包和锁文件无变化；无新增离线组件，本批不要求迁移公司数据库。FAB_MOCK_PERSONNEL_DATABASE_PATH 仅对 local_mock 生效；留空用内存测试数据，指定时为可读的绝对 SQLite 路径。小满（MOCK014 / MFG）是开发样例，不是现场预置账号。正式环境不启用模拟身份，本批未接 Oracle/LDAP，也不扩大 MFG 的业务权限。
3. **启动**：用原平台和已有 Python 环境，从新版目录启动。如果复用旧实例会继续加载旧快照，保留原实例 ID、实例根目录及原部署配置，在固定的新版发布目录运行 python run.py --source-mode worktree。检查 /api/health 的 instance.source_root 已指向新版，instance.root 仍是原实例。Windows 与 WSL 不共享同一实例目录。
4. **验收**：用现场已授权账号核对姓名、主部门、角色和 /api/auth/permissions，检查普通员工没有管理员入口。检查 Tool「查看接口」、窄屏布局与键盘关闭后立即重开个人权限卡。开发侧已完成 B002 重放、逐路径核对及反向还原，Windows 后端 36 项、Edge 5 项通过；未重跑 WSL 或稳定版全量门禁，现场结果待登记。
5. **回退**：先停新版，恢复升级前的源码目录、启动方式与配置。若需从备份恢复实例数据，先另存新版运行期间的数据，不直接覆盖新增业务记录。复查旧版健康状态及原账号权限。等完整现场验收后再登记新基线编号。
