# FAB-Agent

面向 PE / EE 值班工程师的工作台。工程师可以查看基础报表和开班检查，查找 SOP 与历史案例，输入 Lot ID 比较加工路径和机台共性，并在值班智能助手中使用查询、知识检索和光刻 Cpk 排查 Skill。管理员可管理模型、报表目录、共享资料和 Tool / Skill 的可见范围。

仓库附带合成展示数据。公司 MES、报表和身份系统需要在内网对接。模型端点由部署配置指定。Autosystem 当前提供建设中页面。

## 本地启动

需要 Python 3.11 或以上。以下命令使用基础安装，可运行工作台、聊天图片和共享文字资料。首次启动会初始化隔离的本地实例。浏览器访问 http://127.0.0.1:8888，管理页面在 `/admin`，健康检查在 `/api/health`。

**Windows（PowerShell）**

```powershell
py -3 -m venv .venv-win
.\.venv-win\Scripts\python.exe -m pip install -r requirements-base.txt
.\run.bat
```

**Linux / WSL**

```bash
python3 -m venv .venv-linux
.venv-linux/bin/python -m pip install -r requirements-base.txt
bash run.sh
```

共享资料含扫描件或图片文字时，可改用 `requirements.txt` 完整安装，或在基础环境中追加 `python -m pip install -r requirements-ocr.txt`。保留三个清单在同一目录。现有完整环境无需卸包。可设 `FAB_SHARED_OCR=off` 停用识别，无法完整提取的资料会提示失败。聊天图片由获准的视觉模型处理，不依赖 OCR。

默认从当前 Git 提交建立源码快照。开发时给启动命令附加 `--source-mode worktree`，即可从工作树运行。首轮联调可附加 `--seed-days 3` 加快样例数据初始化，或用 `--port 8890` 避开已有实例。

### 值班数据与开班检查

本地空实例默认生成最近 30 天的 GaN 合成履历。已有数据不会自动重建。更新时保留原实例的数据库、模型目录、凭据和用户选择。生产环境请使用已接入的业务来源，勿将本机生成的数据库复制到现场。

开班检查、检查项追问和历史引用共用服务端配置 `FAB_DUTY_CHECKLIST_SOURCE`。未配置时开班检查显示来源不可用，其他页面可继续使用。正式环境需将此项设为已安装的 `fab_agent.shift_checklists` 提供方名称。

仅在本地使用合成数据时，可在启动前设置该变量为 `gan`，读取同一批 GaN v2 模拟履历。旧数据不会自动转为 v2，请在独立空实例试用。`demo` 仅供查看固定样例。

### 知识、聊天图片与交接

- **升级前**，停服并备份原实例、文档、索引、数据库、模型配置和凭据。个人知识库已停用，旧接口通过认证后返回 410，含旧个人引用的会话受限只读。保留旧资料，不自动删除或转为共享。回退时成套恢复原程序和备份，避免新旧实例共写。
- **SOP 与历史案例**可继续使用已有工厂知识与共享资料。由部署端设置 `FAB_KNOWLEDGE_PORTAL_ORIGINS` 允许的来源，管理员再设置知识页面、备用入口和部门。先验证登录、退出和换人隔离。无法嵌入时可独立打开。助手检索另需在后端注册受信的检索适配器、提供用户凭据签发机制、用 `FAB_FACTORY_SEARCH_BACKEND` 选择来源并授权 `search_knowledge`。
- **聊天图片**仅在已核验的内部部署上启用。`FAB_CHAT_VISION_DEPLOYMENTS` 默认无授权。登记条目须与所选模型的 `model_id`、`provider_model`、`api_format`、`base_url` 完全匹配，提供正整数 `max_image_tokens` 上界并通过双图兼容性检查。仅支持回环或私网 IP 地址，需配置有效上下文窗口。图片只随获准的请求发送，不进入共享索引。
- **留言板**默认关闭。启用工号身份后，按逗号在 `FAB_SHIFT_BOARD_DEPARTMENTS` 列出开放部门。主部门同事可回复、接手、交接和解决事项，开班页显示待跟进内容。确认使用东八区 08 时和 20 时交班后再设 `FAB_SHIFT_BOARD_SCHEDULE=day-night`。助手读取留言还需登记并授权 `list_shift_messages` 与 `get_shift_message`。

### 部署配置

- [通用配置模板](.env.example)包含运行和模型配置。管理页使用服务端的 `FAB_ADMIN_API_TOKEN`，请在本地配置自己的值。
- [本地模型模板](.env.local.example)给出 OpenAI 兼容的 Qwen 配置示例。模型连接和凭据由后端管理，已有环境可沿用当前设置。
- Agent 状态默认使用 SQLite。安装 `psycopg[binary,pool]` 后，设置 `FAB_AGENT_STATE_POSTGRESQL_DSN` 可启用 PostgreSQL 试点。已有会话需通过[迁移脚本](scripts/migrate_agent_state_postgres.py)迁移，具体参数见脚本的 `--help`。

## 前后端分工

| 目录 | 维护范围 |
| --- | --- |
| [frontend/static/](frontend/static/) | 用户端和管理端的 HTML、CSS、JavaScript。`app/` 子目录按工作区组织，`app/core/api.js` 是用户端共用 HTTP 客户端。 |
| [app/api/](app/api/) | HTTP 路由、页面模板渲染、请求校验、身份与授权。 |
| [app/agent_runtime/](app/agent_runtime/)、[app/tools/](app/tools/)、[app/skills/](app/skills/) | 助手执行、业务工具和 Skill 装配。 |
| [app/persistence/](app/persistence/)、[app/model_gateway/](app/model_gateway/) | 应用状态存储、模型配置和通信。 |
| [display_mock_data/](display_mock_data/)、[knowledge/](knowledge/)、[cases/](cases/) | 报表样例、SOP 和案例等应用运行资源。 |

### 独立开发前端

前端可以单独复制或检出 `frontend/`，无需安装 Node.js 或构建产物。目录根下应有 `static/index.html` 和 `static/admin.html`。由本地或共享测试环境的 FAB-Agent 挂载这份前端，页面、API、聊天流和附件继续走同一个浏览器来源。

**Windows（PowerShell）**

```powershell
$env:FAB_FRONTEND_DIR = 'D:\work\fab-frontend'
.\run.bat --port 8890
```

**Linux / WSL**

```bash
FAB_FRONTEND_DIR=/path/to/fab-frontend bash run.sh --port 8890
```

从未提交的后端工作树运行时，以上命令加上 `--source-mode worktree`。编辑 HTML、CSS 或 JavaScript 后，刷新浏览器即可查看改动。改变目录路径需重启服务。使用仓库内置前端时，启动命令无需设置 `FAB_FRONTEND_DIR`。

页面联调以同源 `/api/*` 为接口，常用入口为 `/docs`（交互式 API 文档）和 `/openapi.json`（接口定义）。登录凭据、数据源、权限及 SSE 事件由后端提供。后端源码制品单独构建和安装。完整后端可单独提供 API，部署时按需分发前端或配置挂载目录。

从已有前端拆分的提交导出交接包。解压后的目录可直接作为 `FAB_FRONTEND_DIR`。

```bash
git archive --format=zip --output=fab-agent-frontend.zip HEAD:frontend
```

开发计划、测试和验收记录在开发分支维护。发布范围和协作规则见 [AGENTS.md](AGENTS.md)。

## 值班权限与配置

部署时使用独立实例并保留现有数据库、模型和文件目录配置。配置项以 .env.example 为准；敏感配置与实际数据不随分支发布。

- FAB_FRONTEND_DIR 支持独立部署的绝对前端目录。
- FAB_MANUFACTURING_DIRECTORY 指向服务可读的绝对 JSON 路径；由现场确认机台、制程和责任部门映射。
- FAB_EMPLOYEE_LOGIN_MODE 默认 off；local_mock 和 FAB_MOCK_PERSONNEL_DATABASE_PATH 只供本地模拟验证，不接管公司认证。
- 生产环境不应复用演示身份或测试密码。确认已有角色、部门范围和 Skill/Tool 权限后再验收。

离线模块包保留安装及核验脚本；MOD-026 演示资料仅在开发分支维护。
