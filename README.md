# Fab Insight Agent

面向 PE / EE 值班工程师的智能助手，支持当班报表查阅、SOP 与历史 case 复核、制程和设备异常分析。提供制造报表、可复现的 GaN 值班模拟履历、RAG 与模型工具调用。

## 值班工作区

左侧依次为「基础报表」「SOP&历史case」「Autosystem 平台」「值班智能助手」；原制造总览、制程能力和知识库放入底部默认折叠的「所有功能」，原案例库合入「SOP&历史case」的历史case。初始中间总览、右侧助手及其余布局保留。

根目录 [display_mock_data](display_mock_data/README.md) 保存六类报表页面、三份 SOP 和三个历史 case 的合成展示资料。基础报表统一平铺，支持搜索与最近查看；管理员在与运行状态、模型目录并列的「报表目录」中维护侧栏文件夹树、链接、排序及启用状态。SOP/case 支持检索、制程和岗位筛选、关联 SOP 跳转；可将资料填入助手草稿，用户确认发送后才会提交。

用户可在「SOP&历史case」上传资料；解析成功后立即向所有用户共享，失败资料保留状态与原因。管理员可编辑标题、类别、制程，停用或恢复共享；停用后正文和原文下载均不可用。上传资料单独保存在 `runtime/local/shared_documents/`，不写入公开展示目录，也不自动加入 RAG 索引。既有个人知识仍按原方式隔离。

完整应用通过 `/display_mock_data/` 提供静态展示资料。不要向该目录放置公司文档、凭据或真实业务数据。管理员首次保存前，报表目录读取 `catalog.json` 默认链接，之后以 `runtime/local/report_directory.json` 为准。可通过 `FAB_REPORT_DIRECTORY_PATH`、`FAB_SHARED_DOCUMENTS_ROOT` 指定持久路径。正式实例保留自己的模型登记和凭据。LDAPS 支持手动登录，公司目录、员工属性与岗位映射仍需现场验证。早期界面设计见[工作区报告](docs/reports/pe-ee-duty-workspace.md)。

## 已实现能力

- 空的本地模拟实例默认生成最近 30 天的 GaN HEMT 履历。按两个产品实际过站，每天投 4 批，每批 12 片；可在报表和 Lot 共性分析查看 recipe、分腔、返工和 Hold。
- 企业模拟数据适配器按签名游标提供 2,500 万虚拟批次、4.5 亿工序和 36 亿传感器事件，无需在本地物化全部记录
- 企业聚合接口按租户、日期、制程和设备返回确定性投影 KPI、风险排序及数据血缘，Agent 不再从明细样本外推全量结论
- 请求级租户与用户上下文隔离个人知识和历史会话；默认演示身份兼容现有单用户页面
- 用户端与管理端分离：用户端保留个人知识上传和模型选择，管理端按每次问题查看运行记录，并使用 Session ID 标识请求归属，同时支持发布或停用模型
- 模型目录和用户偏好持久化到 AI 运营库；模型凭据由服务端统一管理，不向用户端开放填写入口
- 综合良率、周期时间、Hold、异常数等 KPI
- 周良率趋势、设备健康、缺陷 Pareto、近期异常批次
- 覆盖光刻、刻蚀、CVD、PVD、扩散、离子注入、CMP、清洗和量测，各站点按自身关键量测与规格计算 Cpk
- 九类制程各有一个可复现异常场景，隐藏根因真值不向 Agent 开放
- OpenAI Compatible Agent 多轮工具调用，通过 21 项具名业务工具读取报表、批次和知识；模型填写结构化参数，默认工具清单不提供 SQL 执行能力
- 模型服务瞬时网络错误、429 和 5xx 在首 Token 前自动退避重试；消息使用客户端幂等 ID 防止重复落库
- 工具执行期间实时展开路径；收到最终答案首批 Token 后立即折叠，Markdown 答案流式输出并支持一键复制
- 短追问可引用最近澄清选项或上一条已声明任务，例如“最后一点”和“为什么没有继续”；无法安全恢复上下文时由确定性路由器给出可选择的澄清方向，不调用模型生成伪工具请求
- 用户端执行路径只展示步骤、状态和结果数量，不展示模型请求体；知识型问题先隔离检索个人知识与工厂知识，必要时改写查询，只有所有可用范围均无可靠证据时才允许模型通用知识兜底，并明确标注其不是厂内知识或可核验证据
- 桌面端可拖动值班智能助手左边缘调整面板宽度，双击恢复默认，宽度偏好保存在当前浏览器
- 会话、消息、运行、执行计划、步骤、工具和来源结构化保存到 AI 运营库；独立“历史会话”工作区可搜索、预览、继续、重命名、归档和恢复会话，右侧助手保留快速入口
- 大结果默认保存到独立结果库，聊天展示预览与回读入口；后台可关闭，新运行将提示省略内容未保存。结果随 Session 保留，归档不删除，永久删除后清理，见 [MOD-029 验收与存储说明](docs/reports/mod-029-tool-result-access.md)
- 用户可编辑的会话标题与 Run 问题标识相互独立；每个 Run 显式关联触发它的用户消息和 Session ID，重命名会话不会改写历史请求
- 归档会话会立即移出活跃列表并支持提示条撤销；历史会话支持按筛选结果批量选择、全选和删除，活跃与归档会话可混合处理，删除需要明确确认且不可恢复
- Agent 可观测性：运行成功率、延迟、Token、工具使用和错误类型
- 全 API 请求使用 `request_id` 串联 HTTP、会话、Agent、模型和工具日志，错误响应提供稳定错误码和可重试标记
- 68 个知识章节与 17 个固定格式历史案例
- SQLite FTS5 trigram 双来源 RAG，支持中文检索与引用跳转
- 个人知识库支持私有文件上传、异步解析、分块索引、Agent 三路融合检索、来源跳转、下载、重试和完整删除；扫描 PDF 与 PNG/JPEG/TIFF 设备截图使用安装 wheel 携带的本地模型离线 OCR，保留页码，并对引擎不可用、识别失败和无可索引文本返回稳定失败边界；版本化质量策略还会拒绝低置信或可见无文字内容，避免低质量内容静默入库。

OCR 黄金集由 `python scripts/evaluate_ocr.py` 离线执行，使用仓库固定资产与人工标准答案；模型置信度仅是质量代理信号，不代表准确率。
- 模型服务不可用时自动提供本地规则分析

> 所有数据和知识文档均为演示用途，不代表真实工厂或量产规范。公开数据只用于校准数据形态和统计特征，具体配方、规格与根因均为可复现合成内容。

## 模拟数据依据

当前值班演示使用 `gan-duty-v1`。两个合成产品均经过 MOCVD 外延、多次光刻、刻蚀、独立湿法、薄膜、接触退火和晶圆电测。OPEN 刻蚀的两个版本有不同机台资格、时长和温度，同一产品的两个版本沿用同一 CD 规格。只有过 CP 的批次才计入完工良率。

旧版 DATA-016 的市场规模与预测样本仍用于历史回归。该基准采用以下公开参考。

- [UCI SECOM](https://archive.ics.uci.edu/dataset/179/secom)：校准高维传感器、缺失值、噪声和稀疏异常形态。
- [SEMI E10/E79](https://www.semi.org/en/products-services/standards/step/equipment-performance-metrics)：组织 Productive、Standby、Engineering、Scheduled/Unscheduled Downtime 等设备状态与生产率指标。
- [WM-811K 论文记录](https://scholars.lib.ntu.edu.tw/entities/publication/563e8f2c-74ee-4733-bd62-ba5e409d8424)：校准 None、Center、Donut、Edge、Loc、Random、Scratch 等 Wafer Map 类别和不平衡形态。
- [NIST Control Charts](https://www.itl.nist.gov/div898/handbook/pmc/section3/pmc31.htm)：构造稳定基线、缓慢漂移、突变和控制限异常。

DATA-016 的版本化市场校准档案为 `public-2026-market-anchors-v1`：

- [SEMI World Fab Forecast](https://www.semi.org/en/products-services/market-data/world-fab-forecast) 用于约 2026/2027 年安装产能 `+5%` 趋势的量级校准。
- [TSMC 2025 Annual Report](https://investor.tsmc.com/static/annualReports/2025/english/index.html) 的 2026 年 12 吋约当晶圆出货量 `16–17m`、产能 `17–18m`，仅作为高利用率边界参考。
- [UMC 2025 Q2 results](https://www.umc.com/en/News/press_release/Content/investor/20250730) 的 `76%` 产能利用率与 `22/28nm` 营收占比 `40%`，用于成熟/特殊制程的量级参考；本样例的 28nm 批次目标约为 40%。

上述旧基准会写入制造库的单例 `simulation_metadata`，分类固定为 `synthetic_non_production`。默认固定生成至 `2026-12-25`（可通过 `FAB_SIMULATION_END_DATE` 或 `python -m app.demo_data.seed --end-date YYYY-MM-DD` 覆盖）；`2026-08-11` 至 `2026-12-25` 是已声明的预测合成段，不是实际 fab 记录。良率、周期时间、recipe、规格、传感器、异常根因和每日 76–86% productive utilization 的设备差异均是工程假设，不应被表述为公开市场数据或真实量产事实。

SQLite 连接、部门 Schema 与执行记录位于 `app/persistence/`；数据库文件位置、Journal、ATTACH/TEMP VIEW、FTS 与迁移行为不变。旧的根目录 Python 导入已退役。

审计、HTTP 请求遥测和运行状态位于 `app/telemetry/`；日志结构、脱敏策略、请求关联和运行状态行为不变。

模型注册、兼容性检查、健康熔断和流式协议位于 `app/model_gateway/`；测试和调用方使用 `app.model_gateway.health.db_session` 进行实时 patch。

默认 Route 包含 18 个重复模块节点，覆盖光刻、刻蚀、CVD、PVD、扩散、离子注入、CMP、清洗和量测。`simulation_scenarios` 保存评测根因，但不在 SQL 白名单和 Agent 工具中。

## 前后端分工

用户端和管理端共同维护在 [frontend/static/](frontend/static/)。前端目录可单独复制到联调环境，后端启动前将 `FAB_FRONTEND_DIR` 设置为其绝对路径，目录根下应有 `static/index.html` 和 `static/admin.html`。日常编辑 HTML、CSS 和 JavaScript 后刷新页面即可联调，`/static/*`、`/api/*` 仍同源。完整后端也可单独提供 API。

提交后的前端交接包可用 `git archive --format=zip --output=fab-agent-frontend.zip HEAD:frontend` 导出。开发工作树运行时使用 `--source-mode worktree`。

## 快速启动

项目支持原生 Windows 和 Linux，WSL 也按 Linux 方式运行。需要 Python 3.11 或更高版本，依赖安装在各平台独立的虚拟环境中；无需为了启动 Windows 版本安装 WSL。

### 选择启动入口

- `run.bat` 或 `bash run.sh` 启动完整服务。员工手输账号密码，工作台与 Admin 共用员工会话，最长 8 小时。离岗请主动退出。旧管理令牌不再用于后台登录。认证缺失、off 或认证源未就绪会阻止启动。`--check` 只检查基础运行条件。
- 非回环监听必须设置 `FAB_HTTPS_CERT_FILE` 和 `FAB_HTTPS_KEY_FILE` 的绝对路径，使用服务进程可读的受保护证书链和私钥。只接受同源操作，不从代理头取得身份。若当前登录代码与源码快照不同，使用匹配的发布目录或显式指定 `--source-mode worktree` 运行当前源码，避免启动旧认证逻辑。
- 正式使用 LDAPS 时，在基础环境另装 `requirements-ldap.txt`。按 [.env.example](.env.example) 配置 verified、ldap、LDAPS 地址、独立 CA 绝对路径、搜索基准与只读账号，由部署环境单独注入绑定密码。登录名与规范工号可不同，字段需要现场确认。只有明确映射为 PE、EE 的可信岗位属性才提供相应开班权限。管理员由 FAB 授予。浏览器到正式站点须采用受信 HTTPS，开发回环站点仅用合成账号。
- `quick_start.bat` 或 `bash quick_start.sh` 在本机生成独立、一次性登录的演示超级管理员小满（MOCK014 / MFG），默认打开 PH 留言板。加 `--keep-data` 可在同一端口复用演示存储。退出后重新运行启动器进入。演示不继承正式模型、公司 RAG、业务数据与凭据。
- 如需多人手输模拟工号，请在独立实例显式设置 `FAB_EMPLOYEE_LOGIN_MODE=local_mock` 和临时 `FAB_MOCK_EMPLOYEE_PASSWORD`，仅在本机回环地址登录。模拟员工共用该临时密码，不会连接 LDAP。此模式和快速预览均无需 Java 或 LDAP 客户端。不要在正式实例切换到模拟身份。
- 应急管理由本机运维单独执行 `python run.py --recovery-init`，在终端设置独立应急密码。故障时执行 `python run.py --recovery`，用终端的一次性入口再输入应急密码。只提供本机诊断、独立审计、应急密码维护与退出。不会重置正式超级管理员、查询业务数据或自动修复数据库。限制 `runtime/recovery` 目录为运维账号专用。

部署维护者用 `FAB_INITIAL_SUPER_ADMIN_ID_NO` 指定首位平台负责人的工号。本机可设为 `MOCK014`，其主部门是 MFG。当该实例的租户尚无超级管理员时，此人用本人账密登录并匹配到唯一、有效的人员记录后获任。之后由实名超级管理员在「我的权限 → 进入管理后台 → 人员与权限」查询全公司任一在职工号，选择「超级管理员」并保存。交接时先任命接手人，再撤下原负责人。部门业务准入、普通管理员管辖范围及支援仍使用七个开放部门。工程师在「我的权限」查看有效期与撤销记录。[P2 操作及验收](docs/reports/duty-employee-permissions-p2.md)

本地试用对话授权时，给 `MOCK006` 开通 WET 支援。新对话输入「查昨晚的设备报警」，确认 WET 后可以查看逐条机台记录。在另一条对话明确查询 ET，然后撤销 WET 支援。第一条对话显示只读归档，可从输入区查看权限或新建对话；ET 对话仍可继续。重新授予 WET 后，可在原对话继续追问。[P3 范围与验收](docs/reports/duty-conversation-access-p3.md)

工程师在「所有功能 → 工具与技能」查看主部门、支援部门或全部可用的卡片。点击「在 WET 范围使用」会打开新对话并带入该技能、版本和 WET 范围。管理员在「工具与技能」登记已部署的 Tool，或导入标准 `SKILL.md` 和含参考资料的单技能 ZIP。先核对草稿、开放部门和缺少的依赖，再发布。按部门预览可检查工程师看到的状态。[操作与验收](docs/reports/duty-capability-cards-p4.md)

模型配置读取项目根目录 `.env`，也兼容项目上两级目录的 `.env`；可用 `FAB_PROJECT_ENV_FILE` / `FAB_WORKSPACE_ENV_FILE` 指定。同名变量的优先级为：进程环境变量 > 项目 `.env` > 上两级目录 `.env`。未配置模型密钥也能启动页面、报表和本地规则分析；需要调用模型时再配置密钥。例如：

```dotenv
FAB_MODEL_PROVIDER=deepseek
FAB_MODEL_API_KEY=your-key
FAB_MODEL_BASE_URL=https://api.deepseek.com
FAB_MODEL_NAME=deepseekv4-flash
FAB_DATABASE_PATH=data/fab_history.db
FAB_DATABASE_DIR=data/departments
FAB_SIMULATION_END_DATE=2026-12-25
FAB_SQLITE_JOURNAL_MODE=auto
AGENT_LOG_PATH=logs/agent_events.jsonl
AGENT_RUN_LOG_DIR=logs/agent
AGENT_LOG_MAX_BYTES=5242880
AGENT_LOG_BACKUP_COUNT=5
AGENT_LOG_CONTENT=metadata
MODEL_CONTEXT_TIMEOUT_MS=15000
MODEL_MAX_RETRIES=2
MODEL_RETRY_BASE_MS=500
MODEL_CIRCUIT_FAILURE_THRESHOLD=3
MODEL_CIRCUIT_COOLDOWN_SECONDS=60
MODEL_CIRCUIT_RECOVERY_LEASE_SECONDS=120
FAB_PERSONAL_KNOWLEDGE_STORAGE_PATH=data/personal_knowledge
FAB_PERSONAL_KNOWLEDGE_USER_ID=local-user
FAB_PERSONAL_KNOWLEDGE_API_TOKEN=
FAB_PERSONAL_KNOWLEDGE_MAX_UPLOAD_BYTES=52428800
FAB_ENTERPRISE_MODE=true
FAB_DATA_PROVIDER=synthetic
FAB_DEFAULT_TENANT_ID=demo-fab
FAB_DEFAULT_USER_ID=local-user
FAB_REQUIRE_IDENTITY=false
FAB_MOCK_SEED=20260717
FAB_MOCK_VIRTUAL_LOTS=25000000
FAB_MOCK_CURSOR_SECRET=replace-with-a-long-random-secret
FAB_EMPLOYEE_LOGIN_MODE=verified
FAB_EMPLOYEE_PROVIDER=ldap
```

`MODEL_CONTEXT_TIMEOUT_MS` 的默认值为 15000，允许范围为 1000 至 60000 毫秒。用户开启 Thinking 时，只有主推理/答案循环会启用它；结构化上下文分类始终关闭 Thinking，并在该总时限（跨协议纠正与网络重试）到期后保守降级。审计只记录推理字符数、结束原因和 Thinking 策略，不记录 `reasoning_content` 正文。

模型健康是被动记录：只有实际的上下文或回答请求会更新状态，不会后台联网探测，也不会改写管理员显式兼容性测试结果。`MODEL_CIRCUIT_FAILURE_THRESHOLD` 默认 3、范围 1–10；`MODEL_CIRCUIT_COOLDOWN_SECONDS` 默认 60、范围 1–3600；`MODEL_CIRCUIT_RECOVERY_LEASE_SECONDS` 默认 120、范围 1–3600。仅 HTTP 429、5xx、超时和网络请求失败计数；4xx、协议/JSON/tool-call 契约错误和显式兼容性测试不计数。连续可用性故障达到阈值后会按冷却时间暂停该模型调用，并返回本地规则分析；一次成功的真实调用会恢复健康状态。

模型连接优先读取 `FAB_MODEL_PROVIDER`、`FAB_MODEL_API_KEY`、`FAB_MODEL_BASE_URL` 和 `FAB_MODEL_NAME`。现有部署可继续使用 `DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL` 和 `DEEPSEEK_MODEL` 作为兼容回退；新配置应使用统一变量。凭据仅由服务端托管，不写入模型目录，也不会通过设置 API 或日志暴露。

以下安装示例使用完整依赖和 LDAPS。先按上方说明配置目录与证书。无需 OCR 时将 `requirements.txt` 换成 `requirements-base.txt`。仅做本机模拟时省略 `-r requirements-ldap.txt`，按「选择启动入口」使用独立演示环境。

Windows（PowerShell）首次安装并启动：

```powershell
cd D:\modern_agents\agents\experiment-parallel-platform
py -3 -m venv .venv-win
.\.venv-win\Scripts\python.exe -m pip install -r requirements.txt -r requirements-ldap.txt
.\run.bat
```

如果已安装的 Python 没有 `py` 命令，第一条创建环境的命令也可以用 `python -m venv .venv-win`。
后续直接执行 `run.bat`，会调用 Windows 本机 Python，不调用 WSL，也不需要激活脚本或修改 PowerShell 执行策略。

Linux / WSL 首次安装并启动：

```bash
cd /path/to/experiment-parallel-platform
python3 -m venv .venv-linux
.venv-linux/bin/python -m pip install -r requirements.txt -r requirements-ldap.txt
bash run.sh
```

后续直接执行 `bash run.sh`。原有 `fab-insight-agent` Conda 环境仍可沿用；已激活的环境或
`FAB_CONDA_ENV` 指定的环境也受支持。Conda 不是必需条件。Windows 的 `.venv-win` 和
Linux 的 `.venv-linux` 不能互相使用，两个目录均已忽略，不进入 Git。

两个脚本都调用项目根目录的 `run.py`。也可使用选定环境中的 Python 直接执行：

```bash
python run.py --check
python run.py --port 8890
python run.py --source-mode worktree
```

这里的 `python` 应来自已安装依赖的环境；不激活环境时使用 `.venv-linux/bin/python` 或
`.venv-win\Scripts\python.exe` 的完整路径。`--check` 检查所选 Python、依赖和 SQLite
FTS5 trigram，输出启动位置，不创建实例、生成数据库或启动服务。需要显式选择解释器时，
在调用脚本前设置 `FAB_PYTHON` 为该 Python 可执行文件的路径。

`--port` / `PORT` 默认 8888，监听地址默认 `127.0.0.1`。启动时输出解释器、运行目录、
源码位置和访问地址。首次启动空的 `synthetic` 实例时，启动器生成 30 天 GaN 合成演示数据，截止日默认取 UTC+8 当天，可用 `FAB_SIMULATION_END_DATE` 固定。
`--seed-days` 可用于独立验收环境。实例已有业务数据或历史资料时，启动器跳过生成。
已有旧单库时，停服备份并按该实例配置源库和目标库路径，再通过 `python -m scripts.manage_databases migrate` 显式处理迁移。
配置外部 Provider 时，启动器跳过模拟数据准备。直接启动 ASGI 应用只执行所选的存储初始化和任务恢复，演示数据可通过 `python -m app.demo_data.seed --startup` 准备。

默认 `--source-mode snapshot`：在正常 Git 克隆中从当前提交创建固定源码副本，未提交
改动不进入该副本。每个实例在 `runtime/<instance_id>/` 保存独立数据库、个人知识和日志；
不同平台的默认实例 ID 不同。重复启动同一实例会被进程锁拒绝，不能覆盖正在运行的
manifest。正常文件系统使用目录重命名发布快照；WSL 挂载盘拒绝重命名时，在持锁期间
复制完整内容并最后写入完成标记，未完成副本不会启动服务。没有新增 SHA-256 校验。

Windows 和 Linux 都可从缺少 `scripts/` 的发布目录启动，也可在该目录运行 `run.py --migrate-storage`。新实例的源码快照排除 `scripts/`。
没有 Git 的源码导出目录按白名单复制应用、前端、知识、案例和展示资料等文件，
不复制 `.env`、数据库、日志、虚拟环境或用户工作簿，并明确标为 `unversioned`。
WSL 创建的 Git worktree 元数据可能无法被 Windows Git 识别，此时原生 Windows 使用
同一导出副本方式，不改写 `.git`。需要固定提交来源时，使用本机 Git 可识别的克隆。

开发中需要立即使用未提交修改时，显式使用 `--source-mode worktree`；这会直接读取当前
源码与静态文件，不提供源码固定承诺，数据和日志仍按实例隔离。没有 Git 时默认生成新的
实例 ID，避免修改后的源码静默复用旧副本；显式复用未版本化实例目录会继续使用原副本。

可通过 `FAB_INSTANCE_ID` / `FAB_INSTANCE_ROOT` 指定实例。不要让 Windows 与 Linux / WSL
共用同一个实例目录；启动器拒绝另一平台的既有实例，运行目录管理器也保护异平台实例。
实际路径可在 `/api/health` 的 `instance.root` 与 `instance.source_root` 中核对。

运行目录检查与清理命令两端相同，使用各自环境的 Python；默认仅输出计划，只有
`--apply` 才删除符合条件、未运行且属于当前平台的实例：

```bash
python scripts/manage_runtime.py list
python scripts/manage_runtime.py prune --keep 3 --older-than-days 3
python scripts/manage_runtime.py prune --keep 3 --older-than-days 3 --apply
```

文本文件继续统一为 UTF-8 / LF，Windows 批处理也保持 LF；不要在切换操作系统时改写
整库换行符。数据库与虚拟环境不随 Git 同步，迁移时分别准备。

本并行方案默认使用独立端口。用户端访问 <http://127.0.0.1:8888>，管理端访问 <http://127.0.0.1:8888/admin>，接口文档位于 <http://127.0.0.1:8888/docs>。

企业模拟数据接口、租户请求头和真实数据源替换契约见 [企业化并行方案](docs/enterprise-transition.md)。
用户端、管理端、模型发布和管理认证边界见 [用户端与管理端分离设计](docs/user-admin-separation.md)。
项目已完成项和后续任务按工作流维护在 [TODO 总清单](TODO.md)。

## 模型切换

点击用户端右上角的模型按钮，可以在管理端已发布模型中切换。用户不能自行填写模型名称、API 地址或 API Key。新数据库默认发布：

- `deepseekv4-flash`
- `deepseekv4-pro`

管理员可以在 `/admin` 发布新的 DeepSeek 或 OpenAI Compatible 模型，并声明四项能力。发布、重新发布和能力编辑均只写本地目录，不会访问上游模型服务，也不会被兼容性结果阻止。管理员可按需主动执行有界兼容性探针：它使用服务端托管凭据，检查 SSE 增量与完成、严格的工具调用 ID/type/name/`ok=true`、最低上下文负载、共享 structured context 契约，以及已声明的 Thinking 回答、工具续接和原生多模态；工具参数探针使用有界输出预算并严格验证结果，避免参数截断造成假阴性。DeepSeek Thinking 工具请求不强制 tool choice，并在续接时携带服务端返回的 reasoning 内容。每次测试会产生少量模型调用成本。测试结果只记录检查项、通过或失败摘要和时间，不保存模型响应或推理正文，也不自动更改能力、发布或健康状态。模型目录持久化保存 `model_id`、显示名称、Provider Model、Base URL、能力与发布状态；能力字段为 `streaming`、`tool_calls`、`thinking` 与 `native_multimodal`，前两项默认开启、后两项默认关闭，旧目录会无损补全。用户模型目录会返回当前模型和每个选项的能力；聊天输入区的 Thinking 开关只会在当前模型声明支持时启用，切换至不支持模型会自动关闭并在点击时显示应用内提示。请求 `thinking=true` 时，服务端会在创建会话或运行记录前拒绝不支持该能力的模型。停用模型会立即从用户选择列表移除。

探针默认每项最多 12 秒、上下文 32768 字符；可通过 `MODEL_COMPATIBILITY_TIMEOUT_SECONDS`（1-60）和 `MODEL_COMPATIBILITY_CONTEXT_CHARS`（1024-65536）调整。每次手动测试会进行少量短输出请求，应按所选 Provider 的实际计费评估额度。

也可以直接调用：

```text
GET  /api/settings/model
POST /api/settings/model
```

```json
{
  "model": "deepseekv4-pro"
}
```

模型偏好按租户和用户写入 AI 运营库。接口只接受已发布的 `model_id`，额外提交 `api_key` 等字段会被拒绝。当前样例由服务端 `.env` 的 `FAB_MODEL_API_KEY`（或兼容的 `DEEPSEEK_API_KEY`）提供模型凭据；生产环境应替换为企业 Secret Manager 或受管模型网关。

如独立环境缺少依赖：

```bash
conda run -n fab-insight-agent python -m pip install -r requirements.txt -r requirements-ldap.txt
```

## 常用命令

重建本地 GaN 值班样本时，先停止读取该目录的实例。下例只替换三份已识别的合成业务库；使用具名实例时，将目录改为该实例的 `data/departments`。保留现状用于回退时，应先备份这三份文件。

```bash
python -m app.demo_data.gan_publish --directory data/departments --days 30 --end-date 2026-12-11 --replace-demo
```

安装测试依赖并运行快速质量门（非 `tests.system.*` Python、Node、静态 JS、RAG/OCR/Playbook 黄金集、Ready 性能基准与脱敏 Trace 回放）：

```bash
conda run -n fab-insight-agent python -m pip install -r requirements-test.txt
conda run -n fab-insight-agent python scripts/run_quality_gate.py quick
```

完整质量门会先覆盖非系统 Python，再以独立进程逐个运行 `tests/system/` 的五个领域模块并合并 coverage。每个模块在导入应用前通过 SQLite backup 创建部门参考数据库的一致临时快照，个人知识、日志和数据库状态不会跨模块共享；耗时预算与结果报告分别位于 `evaluations/system_test_budgets.json` 和 `runtime/quality/system_test_timings.json`。QA-004 的 `evaluations/trace_replay_matrix.json` 以 7 个脱敏 case 固定 Router、计划、范围、工具、证据、结构化提交和调用次数契约，并通过 `scripts/evaluate_trace_replay.py` 在零真实模型、零网络条件下执行。

浏览器回归首次使用前安装固定的 Node 依赖和 Chromium；它在独立的 `127.0.0.1:8899` 启动当前工作树、为五个部门库创建临时 SQLite 快照，并禁用真实模型凭据，因此不会使用 8888 的手工实例或调用上游模型：

```bash
npm ci
npm run install:chromium
npm run test:e2e
```

维护者确认稳定版本后，完整质量门会运行全部 Python 分支覆盖率（`app/*` 不低于 80%）及同一组前端、RAG 与 Playbook 检查：

```bash
conda run -n fab-insight-agent python scripts/run_quality_gate.py full
```

## CI 质量门

维护者确认稳定版本后，可在 GitHub Actions 的 `Quality gate` 选择分支并勾选 `stable_release_confirmed` 运行。日常开发在本地按改动范围运行定向验证。

| 检查 | 执行内容 |
| --- | --- |
| `Full quality gate` | Ubuntu 24.04 上运行完整离线门，包括后端、Node、离线评估和 Chromium。 |
| `Windows platform gate` | 原生 Windows 上验证 `run.bat`、前端挂载、文件与状态隔离，以及主要值班浏览器流程。 |
| `PostgreSQL state integration` | Ubuntu 24.04 上使用本次任务专用的 PostgreSQL 17 实例，验证状态迁移、事务回滚和并发幂等。 |

稳定版本验收使用 `python scripts/run_quality_gate.py full`。原生 Windows 定向验证使用 `python scripts/run_quality_gate.py platform`。在干净检出树生成数据时，设置 `CI=true` 并加 `--prepare-data`。离线模式只保留所需的系统和测试工具环境，应用读取空配置。可选 PostgreSQL 验收显式使用 `FAB_POSTGRES_PILOT_TEST_DSN`，指向一次性测试库。完整验收口径见 [测试策略](docs/testing-strategy.md#托管-ci)。

直接运行 Python 测试：

```bash
conda run -n fab-insight-agent python -m unittest discover -s tests -v
```

## 架构

```text
用户端 /                  管理端 /admin
报表·对话·个人知识·模型选择   用户状态·运行记录·模型发布
            \              /
                 FastAPI
              /            \
       报表与 Agent 工具      管理 API
              \            /
        部门数据库联邦 · 模型目录 · 联合 RAG
```

Agent 不直接访问数据库连接，而是通过 `app/agent_runtime/tools/` 中的工具目录工作；运行编排位于 `app/agent_runtime/service.py`，模型流协议位于 `app/model_gateway/streaming.py`。运行时、脚本和普通回归从 `app.intent_runtime/`、`app.planning_runtime/` 导入 Router/Planner。旧根目录 Python 导入路径已退役。任意 SQL 仅允许单条 `SELECT`，限制在四张制造数据表并最多返回 100 行；数据库写入、DDL、PRAGMA 和系统表访问均被拒绝。

## 部门数据库治理

历史 SOP/case 与个人上传、运行状态分库。默认目录如下；使用启动器时，应用状态位于所选实例的 `runtime/<instance>/state/`，历史/模拟业务库位于该实例的 `data/departments/`：

| 部门所有者 | 数据库 | 负责数据 |
|---|---|---|
| 制造运营 | `manufacturing_operations.db` | 批次、工序履历、模拟场景 |
| 设备工程 | `equipment_engineering.db` | FDC传感器、SEMI E10状态、设备事件 |
| 良率质量 | `yield_quality.db` | 缺陷、晶圆图、缺陷标准目录与别名 |
| 工艺知识管理 | `process_knowledge.db` | 知识文档、章节、历史案例、FTS5索引 |
| 运行状态 | `runtime/local/state/ai_operations.db` | 会话、消息、Agent运行、执行计划、步骤状态、工具事件、回答来源、模型目录、用户模型偏好 |

| 个人上传 | `runtime/local/state/personal_knowledge.db` | 个人上传元数据、分块、全文索引、处理任务；原始文件路径保持不变 |
| 大结果 | `runtime/local/state/tool_results.db` | 与 Session 绑定的工具结果及回读引用，独立连接 |

前四个文件仍位于 `data/departments/`。应用演示组合挂载历史、运行、个人及三个业务库并提供兼容读取视图，结果库使用独立连接。跨部门关系通过启动治理检查验证；各部门库内部继续使用外键和唯一约束。旧单库 `data/fab_history.db` 仅作为迁移源保留，不再承担运行写入。

旧布局必须在停服维护窗口显式迁移，默认仅预览、不改数据：

```bash
python -m app.persistence.storage_maintenance --knowledge data/departments/process_knowledge.db --agent data/departments/ai_operations.db --results data/departments/tool_results.db --destination runtime/local/state
# 核对来源后，在相同命令末尾追加 --apply；若原来没有结果库，省略 --results。
```

已有启动实例用 `FAB_INSTANCE_ROOT` 指定原实例，再运行 `python run.py --migrate-storage`。启动器持有实例锁，使用当前安装版本的迁移代码读取旧库并备份，保留旧实例的源码快照和模型配置。正常启动仍按所选源码模式运行。详细路径、恢复和限制见[存储分离报告](docs/reports/issue-2-runtime-storage-separation.md)。

`FAB_SQLITE_JOURNAL_MODE=auto` 会在 WSL 的 `/mnt/*` Windows 挂载盘上使用 `DELETE` journal，避免 DrvFs 不支持 WAL 共享内存锁而产生 `disk I/O error`；Linux 本地文件系统继续使用 `WAL`。也可以显式设置为 `DELETE` 或 `WAL`。

常用治理命令：

```bash
# 从旧单库迁移；目标库已有数据时不会覆盖
conda run -n fab-insight-agent python -m scripts.manage_databases migrate

# 检查完整性、行数、跨部门孤儿、未来数据、目录和FTS同步
conda run -n fab-insight-agent python -m scripts.manage_databases check

# 在线备份五个部门库并生成manifest.json
conda run -n fab-insight-agent python -m scripts.manage_databases backup

# 回收WAL文件
conda run -n fab-insight-agent python -m scripts.manage_databases checkpoint
```

数据库Schema版本记录在每个部门库的 `schema_migrations` 表中。测试使用临时知识库和AI运营库，不再向演示会话写入测试数据。

Agent 在输出 `run_started` 后立即写入运行占位记录，计划生成和工具执行会实时推进 `agent_execution_plans`、`agent_plan_steps` 与 `agent_tool_events`。服务重启时，未正常完成的运行和正在执行的步骤会被标记为 `interrupted`，保留已完成步骤和下一恢复边界。用户可通过 `GET /api/agent-runs/{run_id}/audit` 读取本人 Run 的计划快照、步骤、工具事件和有序回放时间线；历史会话中的助手消息也会附带对应 `execution` 快照，旧会话没有计划记录时保持兼容。

## 知识库与历史案例库

个人知识库、权限隔离、上传处理，以及从 SQLite/FTS5、PostgreSQL/pgvector 到独立向量与全文检索集群的分级 RAG 方案，见 [个人知识库与分级 RAG 架构设计](docs/knowledge-base-rag-architecture.md)。当前网页可在“知识库”页面切换到“我的知识”，上传、查看处理进度、预览、下载、重试或删除个人文档。个人知识不共享；实现状态统一维护在 [RAG 与知识库 TODO](docs/todos/rag-knowledge.md)。

以上个人知识功能与下列接口清单仅记录早期设计。当前版本已停用个人文档入口，保留原有资料。访问工作台和管理端均使用员工会话，历史资料令牌不能用于登录。

第一期上传接口：

```text
POST   /api/knowledge/personal/documents
GET    /api/knowledge/jobs/{job_id}
GET    /api/knowledge/personal/jobs/events
GET    /api/knowledge/personal/documents
GET    /api/knowledge/personal/documents/{document_id}
GET    /api/knowledge/personal/documents/{document_id}/content
GET    /api/knowledge/personal/documents/{document_id}/file
PATCH  /api/knowledge/personal/documents/{document_id}
DELETE /api/knowledge/personal/documents/{document_id}
POST   /api/knowledge/personal/documents/{document_id}/retry
POST   /api/knowledge/personal/search-preview
GET    /api/knowledge/personal/chunks/{chunk_id}
```

左侧“知识库”包含 17 份制造文档、68 个稳定引用章节，覆盖光刻、刻蚀、CVD、PVD、扩散、离子注入、CMP、清洗、量测、SPC、Hold、Recipe 变更、根因分析、良率和数据治理。

左侧“案例库”包含 17 个结构化案例。案例源文件为 `cases/historical_cases.json`，每条记录必须包含：

```text
case_id, title, process_step, equipment_id, occurred_date, severity,
problem, solution, result, summary, tags
```

其中核心复用格式固定为“问题、解决方案、解决结果、案例总结”。启动时会校验字段并重建 trigram 索引。Agent 内部的 `search_knowledge` 会按当前服务端用户联合检索个人知识、正式知识和历史案例；公共 `/api/rag/search` 仍只返回正式知识与历史案例，避免绕过个人知识鉴权。三类引用分别为：

- `PERSONAL-UUID`：当前用户的个人知识片段，可跳转到个人文档对应页。
- `KB-数字`：正式知识章节，可跳转到知识库对应位置。
- `CASE-...`：历史案例，可跳转到案例详情。

当前 L0 使用关键词检索，并针对九类制程加入中英文术语扩展，例如中文“光刻技术原理”可召回英文 `photolithography` 文档。它不是通用语义翻译；进入 L1 后仍应使用多语种 Embedding 与混合检索覆盖更广泛的跨语言表达。

案例只用于生成根因假设，不能单独证明当前问题具有相同根因。

### 检索治理与重排

知识治理配置位于 `knowledge/catalog.json`，包含版本、生效日期、责任人、状态、权威等级、适用站点和标签。案例治理配置位于 `cases/catalog.json`，包含结构化症状、已验证根因、根因置信度、验证方法、复发状态、审批人和案例状态。

检索流程：

```text
中文 trigram 候选召回（每来源 Top 30）
  -> 查询实体推断（站点 / 设备 / 缺陷）
  -> Active / Validated 状态过滤
  -> 站点、设备、缺陷、权威和案例置信度加权
  -> 低置信度案例抑制
  -> 知识与案例来源多样化
  -> 最终 Top 1-10
```

每个结果包含 `retrieval.lexical_rank`、`final_score`、`confidence`、`selection_reason` 和实际过滤条件。可通过只读调试接口检查：

```text
GET /api/rag/search?q=CMP-03划伤&process_step=CMP&equipment_id=CMP-03&defect_type=Scratch
```

### RAG 回归评测

黄金评测集位于 `evaluations/rag_gold.json`，当前覆盖10类典型问题。运行：

```bash
python3 scripts/evaluate_rag.py
```

评估输出包括命中率、来源覆盖率、MRR 和错误案例命中数。新增知识、案例或修改排序算法后，应先通过该评测再合并代码。当前基线要求全部问题命中、所需来源类型完整且错误案例命中为0。

## Agent 意图路由

每次 Agent 运行会在首次模型调用前执行确定性 Intent Router。路由结果随接口结果保存在 `intent_route`，包括 `intent`、`candidate_intents`、`process_steps`、`equipment_ids`、`time_range`、`data_requirements`、`risk_level` 和需要澄清的问题。路由只限定分析范围和推荐取证工具，不作为制造事实；未知或相近的多意图问题会要求澄清，不会静默猜测查询目标。

Router 之后会为制程能力异常、良率下降、设备故障、批次追踪和 SOP 查询选择版本化 Domain Playbook。接口结果中的 `domain_playbook` 保存模板编号、Schema 版本、Playbook 版本、必需/可选证据、字段契约、验收条件、分析问题、答案结构和安全约束。歧义问题只返回候选模板，澄清前不会混合执行；未覆盖意图继续使用通用 Agent 规则。

结构化 Planner 再将路由范围和已选 Playbook 实例化为 `execution_plan`。计划包含稳定的 `plan_id`、工具步骤、参数及其来源、证据编号、步骤依赖、验收条件和调用预算；相同问题、路由和 Playbook 版本会生成相同计划。`status=ready` 时服务端校验依赖图并按稳定依赖顺序执行获准工具，模型只接收已验证证据并通过 `submit_analysis` 综合，不再选择业务工具；失败依赖会阻断下游，模型不可用时保留取证结果并返回证据安全降级说明。`ToolLoopGuard` 继续强制总调用数、单工具次数、精确参数和结果进展；歧义、未知意图或缺少制程/批次编号时生成零工具步骤并要求澄清，未覆盖意图仍使用通用 Agent Loop。

每轮工具执行后，确定性 Evidence Validator 会将实际参数和结果与计划证据契约匹配，并在接口结果的 `evidence_validation` 中返回必需证据覆盖率、字段覆盖、缺失或部分证据、空结果、小样本、结果截断、时间或范围偏差、低置信度来源、规格或文档事实冲突，以及 `allowed_conclusion_strength`。结论强度依次为 `insufficient`、`hypothesis_only`、`supported_with_limits` 和 `supported`；未使用领域 Playbook 时为 `not_applicable`。最新报告会在下一轮综合前注入模型上下文，且所有等级均不允许把相关性表述为已证明因果。

领域分析的最终输出通过 `submit_analysis` 提交给 Answer Synthesizer。提交内容将事实、推断、待验证假设、建议、限制和来源分开；服务端只允许引用 Validator 已接受的数据工具和知识来源，无引用事实、伪造来源、因果性措辞或超过允许等级的结论会被删除或降级。最终 Markdown 固定包含七个可审计章节，并保存在 `answer_contract` 与 `answer_synthesis` 元数据中。若模型未使用结构化提交，服务端使用 `repaired` 兼容路径生成受限答案。这里展示的是面向用户的分析摘要和验证方法，不是模型隐藏思维链或逐 token 推理。

## Agent 日志与监控

前端“Agent 监控”页面每 30 秒刷新一次，也可直接查询：

```text
GET /api/monitor/summary?hours=24
GET /api/monitor/events?limit=100
```

汇总日志默认写入 `logs/agent_events.jsonl`，达到 5 MB 后轮转并保留 5 份；每次请求或运行的完整事件同时写入 `logs/agent/YYYY-MM-DD/<request_id|run_id>.jsonl`。API 响应通过 `X-Request-ID` 返回请求编号，`request_id` 会继续写入该请求触发的 Agent、模型和工具事件。

主要事件：

- `api_request_started` / `api_request_finished`：接口、状态码、耗时和请求编号
- `api_exception`：未预期服务端异常及测试模式下的完整堆栈
- `agent_run_started`：问题长度、问题指纹和历史消息数
- `intent_routed`：结构化意图、制程、设备、时间范围、数据需求和风险等级
- `playbook_selected`：模板选择状态、Playbook 编号、版本和歧义候选
- `execution_plan_created`：计划编号、Planner 版本、步骤数、证据数、预算和缺失输入
- `loop_guard_initialized`：总预算、单工具预算、重复参数限制和无进展轮次限制
- `evidence_validation_completed`：必需证据覆盖率、风险数、冲突数和允许的结论强度
- `answer_synthesis_completed`：结构化提交状态、降级声明数、非法来源数和措辞调整数
- `model_call_finished`：模型、延迟、Token 和状态
- `model_call_retry_scheduled`：重试原因、次数和退避时间
- `tool_call_blocked`：被重复参数、总预算、单工具预算或仅综合模式拦截的调用
- `tool_call_finished`：工具名、延迟、返回行数和状态
- `loop_guard_round_finished`：每轮调用、唯一证据、拦截数、无进展计数和停止原因
- `agent_run_finished`：总耗时、模式、工具数、来源数和最终状态

审计事件 envelope 使用 `schema_version`/`audit_schema_version=1.4`，组件版本另存为 `turn_decision_schema_version`，不能覆盖审计版本。`agent_run_finished` 保留旧 `source_count`，同时用 `knowledge_source_count`、`tool_evidence_count` 和 `total_reference_count` 区分知识来源、被答案引用的工具证据和总引用。监控摘要按 Run 暴露 `context`、`routing`、`retrieval`、`tools`、`synthesis`、`stream` 六阶段耗时以及窗口 P50/P95；旧日志读取时增量补齐兼容字段，不改写历史文件。DecisionArbiter Trace 只保存受限候选枚举、来源、置信度、选中/拒绝状态和策略原因，不保存模型隐藏思维或原始问题正文。

默认不记录 API Key、Authorization、完整问题、工具参数、SQL、模型回答或工具返回值。日志目录已加入 `.gitignore`。生产部署时应限制监控 API 权限，并将日志发送到 Loki、ELK、OpenTelemetry Collector 等集中系统。

日志内容模式：

- `metadata`：只记录长度、哈希、状态和指标，适合生产默认配置。
- `redacted`：保留脱敏摘要，适合预发布环境。
- `full`：记录完整问题、历史消息、模型请求/响应、工具参数/结果、RAG 内容、最终答案和错误堆栈，适合受控测试环境。

完整日志默认不会仅因 `AGENT_LOG_CONTENT=full` 而启用。仅限受控测试时，同时显式配置以下三项：

```dotenv
AGENT_LOG_CONTENT=full
AGENT_LOG_FULL_TEST_MODE=true
AGENT_LOG_FULL_EXPIRES_AT=<replace-with-timezone-aware-ISO-8601-UTC-timestamp>
```

到期时间必须包含时区、位于未来，且不得晚于服务启动时间后的 24 小时；缺少测试开关、时间无效/无时区、已到期或超过上限时，运行中的服务会在下一条日志写入时自动回退到 `metadata`，无需重启。启用完整日志或变更环境配置仍需正常重启服务；只有已启用窗口的到期回退会在线生效。即使在完整模式下，API Key、Authorization、密码、Secret、Cookie 和访问 Token 字段仍会强制替换为 `<redacted>`。完整日志可能包含批次号、SQL、制造数据和对话内容，因此不得提交 Git，也不应暴露监控 API 到公网。

## 目录

```text
app/
  __init__.py   包锚点
  main.py       FastAPI HTTP 入口与静态站点（`app.main:app`）
  core/         配置与身份上下文
  api/          FastAPI 路由、依赖与服务
  agent_runtime/service.py OpenAI Compatible 工具调用循环与系统约束
  intent_runtime/ 确定性问题分类、范围抽取与风险路由
  manufacturing/       制程定义、六类 Playbook、报表、模拟 Provider 与种子数据
  model_gateway/       模型注册、兼容性、健康熔断与流式协议
  persistence/         SQLite 连接、部门 Schema、迁移与执行记录
  telemetry/           审计日志、HTTP 请求遥测与运行状态
  planning_runtime/ 结构化工具计划、参数绑定、依赖与运行时预算策略
  conversation/ 上下文解析、会话生命周期与 Turn/仲裁决策
  agent_runtime/execution/loop_guard.py 工具预算、重复调用检测、证据进展与可解释终止
  knowledge/    FTS5 trigram 知识与案例联合检索、OCR 与检索决策
  evidence/     证据语义、验证与答案综合
  personal_knowledge_runtime/service.py 个人知识 API 服务与实时 patch 命名空间
frontend/static/ 报表、值班助手与管理端页面
knowledge/      虚拟厂内 SOP / 控制计划
cases/          固定格式历史案例 JSON
evaluations/    RAG 黄金问题与预期来源
scripts/        开发检查、运维、模块交付和离线评估工具
data/           生成的 SQLite 数据库
tests/          关键链路测试
logs/           Agent JSONL 审计日志（不提交）
```

## 接入真实 C# 系统

制造业务读取沿 `Agent / Skill / Workflow → Tool Dispatcher → Tool Handler → Data Port → Adapter → 数据源` 接入。为对应业务 Port 实现调用 ASP.NET Core 报表 API 或其他已授权接口的 Adapter，在装配层显式替换来源；已有工具输入、结果和 Scope 契约保持一致时，可复用原 Handler 与 Ready/Loop。不要让模型生成 SQL、连接串或任意查询文本。业务数据库的受控 SQL 留在 Adapter 中；会话、Checkpoint 和知识管理等内部读写另经 Store/Repository Port。

七类 Port、21 项工具的来源替换与离线演示见 [MOD-009 报告](docs/reports/mod-009-tool-sources.md)。`app/api/report_service.py` 仍服务部分旧 API/Python 消费者，直接替换其函数不能代表所有原生工具已接入公司系统。实际接入需逐项确认字段、统计口径、标识映射、来源/Scope、认证、行级权限、审计、超时和接口限额；失败时不隐式改用模拟来源。来源接入与整体分块搬迁分别按 [MOD-025 / MOD-027 计划](docs/architecture-modularization-master-plan.md#p5模块交付与内网集成) 验收，真实公司接口尚未接入。
