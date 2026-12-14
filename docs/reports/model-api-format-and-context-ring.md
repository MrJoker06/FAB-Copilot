# 聊天上下文圆环与模型 API Format

2026-12-09，开发分支 `feat/pe-ee-duty-workspace`，开发起点 `7173e6f`。B002 仍为经维护者确认的内网安装版本，本轮在隔离开发实例验收。当前交付候选树、文件清单和安装步骤见[根目录 DIFF](../../DIFF)和[内网手动更新手册](../manual-update-guide.md)。

## 工程师与管理员入口

工程师在发送按钮左侧看到一个圆环。默认不占用另一行，悬停、Tab 聚焦或点按可查看详情。Esc、再次点按或在外部点按可关闭。占比为最近一次实际模型请求的输入 tokens 除以登记的生效部署窗口。测试服务回报 1,240 输入 tokens，窗口登记为 80,000，界面显示 1.6%。输出、历史多次调用的累计用量和未发送的草稿均不计入这个数字。估算、窗口未配置、未产生读数与被窗口拦截的状态各自有文案。无法确定占比时用虚线环。切换模型或部署配置后清除旧读数。

管理员在「模型目录 → 发布模型」或现有条目的「编辑能力」选择 **API Format**。自定义 / 内网服务使用部署方给出的服务地址及模型标识。请求格式决定 HTTP 路径、消息与工具的编码、流结束条件和用量读取方式。**Reasoning Parameters** 单独显示或选择该格式的参数。模型标称上限和部署窗口继续分别登记。保存能力声明在本机生效，显式操作「兼容性探针」才会向服务发验证请求。

| API Format | 请求与流 | 工具续接与输入用量 |
| --- | --- | --- |
| OpenAI Chat Completions | 维持原 API Base，路径后接 `/chat/completions`。流为 SSE，结束事件为 `[DONE]`。 | `tool_calls` 与 `tool_call_id` 对应，计 `usage.prompt_tokens`。Qwen 聊天模板继续使用 `chat_template_kwargs`。[Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) |
| OpenAI Responses | `/v1/responses`，发送 `input`，以 `response.completed` 确认完成。显式发送 `store: false`。 | `function_call_output` 按 `call_id` 对应，计 `usage.input_tokens`。有工具时请求 `reasoning.encrypted_content`，同轮需要的原生项留在内存续接。[流式事件](https://developers.openai.com/api/reference/resources/responses/streaming-events)、[函数调用](https://developers.openai.com/api/docs/guides/function-calling)、[无状态推理](https://developers.openai.com/api/docs/guides/reasoning) |
| Anthropic Messages | `/v1/messages`，系统指令、内容块与 `x-api-key` 按 Messages 编码，读到完整 `message_stop`。 | `tool_result` 对应 `tool_use_id`。输入数包含非缓存、读缓存与写缓存的输入 tokens。有签名的工具轮保留原内容块供同轮续接。显式 JSON Schema 使用原生 `output_config.format`。仅要求 JSON 对象时发出结构指令，再验证返回值和应用字段。[流式事件](https://platform.claude.com/docs/en/build-with-claude/streaming)、[结构化输出](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)、[Thinking](https://platform.claude.com/docs/en/build-with-claude/extended-thinking) |
| Ollama Chat | `/api/chat`，解码逐行 JSON，读到 `done: true`。原生服务支持免密，反向代理要求凭据时可为该模型登记。 | 使用原生工具参数对象，按原调用还原 `tool_name`。计 `prompt_eval_count`。本次支持布尔 `think`，工程师看到关闭 / 开启。部分服务要求字符串档位，另需与该部署验证。[Chat](https://docs.ollama.com/api/chat)、[工具调用](https://docs.ollama.com/capabilities/tool-calling)、[Thinking](https://docs.ollama.com/capabilities/thinking)、[鉴权](https://docs.ollama.com/api/authentication) |

自定义原生格式采用本模型的凭据文件条目或按模型编号命名的环境变量。原 Chat Completions 登记保留既有凭据解析顺序。新格式用同一编码和解码器服务于运行时与管理端探针。原生格式返回未提供的工具、缺失或重复的调用编号、无效参数、缺少协议结束事件或必需的工具续接签名时会拒绝。模型返回工具请求后，仍由原有执行路径核对是否允许执行。签名与加密项只在当前模型会话内复用。

## 本地 Qwen 登记

只读核对本机原 P4 工作台的模型库和本地登记文件。两处均有已发布的 `qwen38-27b-q4km`（Local Qwen3.8-27B），端点相符，已有 1 条工程师选择记录。原登记默认 `xhigh`，可选 `low / medium / xhigh`。本次没有对该实例执行发布、凭据更新、兼容性探针或模型推理。验收仅在一次性实例中写入测试数据。系统测试在原格式的测试模型已发布、有专属凭据且已被选择的条件下，登记另一原生格式，再逐字节核对本地配置与凭据文件，复查发布状态、端点、选择和档位。浏览器另外验证重启后的管理页与工程师选择器。

## 定向复验

Windows 使用项目 `.venv-win/Scripts/python.exe`，WSL 使用 `.venv-linux/bin/python`。各平台浏览器使用本平台的应用进程和 Chromium。测试服务只监听回环地址，测试数据与凭据为合成值。

```text
python -m unittest tests.test_chat_context_window tests.test_model_gateway_module_boundaries tests.test_model_capabilities tests.test_model_gateway_port tests.test_model_transport_portable tests.test_model_compatibility tests.system.test_model_governance tests.test_model_api_formats tests.test_model_credentials tests.test_browser_test_server
node --test tests/admin_model_governance.test.js tests/app_sessions_chat.test.js tests/model_capabilities.test.js tests/thinking_control.test.js tests/app_layout_bootstrap.test.js
node node_modules/@playwright/test/cli.js test tests/e2e/chat-context-window.spec.js tests/e2e/admin-governance.spec.js tests/e2e/employee-login.spec.js --grep "E2E-ADMIN-002|a custom deployment|local Qwen registration" --reporter=line
python scripts/check_repository.py
python scripts/build_portable_unit.py model_transport --output-dir <unit-dir> --verify
python scripts/build_module_release.py --build-id <candidate-id> --output <delivery>
python -I <delivery>/verify_module_release.py --delivery <delivery> --wheelhouse <offline-wheels> --work-dir <outside-repo> --report <report>
git diff --check
```

浏览器覆盖从后台登记自定义模型、配凭据、切换协议、点击兼容性探针，到工程师从聊天发送和查看读数。实测包含四种协议的实际 URL 与消息结构、三种新增格式的应用结构化上下文探针、Ollama 免密调用、同步 / 流式用量、刷新恢复、服务缺少 usage 后转估算、64-token 窗口拒绝且上游零调用、切换模型及修改窗口后旧读数清除。桌面为 1440 × 900，窄屏为 390 × 844，另核对输入、附件、圆环和发送按钮的屏内位置。桌面及窄屏截图来自隔离测试账号。

Windows 截图在 `runtime/quality/model-api-review/screens/`，WSL 在 `runtime/quality/model-api-review/screens-wsl/`。两处均包含 `chat-ring-desktop.png`、`chat-ring-hover.png`、`chat-ring-narrow.png`、`chat-ring-tap.png`、`admin-desktop.png` 和 `admin-narrow.png`。

首次对新增格式执行浏览器管理探针时，两平台都出现 422。原因是浏览器测试启动器新建测试连接时丢失了已选格式。现仅向原有协议夹具注入它专用的测试凭据，并保留连接其余字段。首次对候选树做仓库外组合安装时，两平台的模型包通过，Tool/Skill 组合拒绝导入模型网关。已由装配处提供连接的凭据策略，Runtime 读取连接声明，工具离线环境可独立加载。

WSL 浏览器还捕捉到带入开班检查后、打开助手的延迟聚焦会把焦点从圆环拉回输入框。现打开时立即聚焦，同时保留平滑滚动。两平台用真实 Tab 键复验了圆环的焦点与提示关闭行为。

| 最终复验 | Windows | WSL |
| --- | --- | --- |
| Python 定向回归 | 103/103 | 103/103 |
| Chromium 管理、聊天与 Qwen 回归 | 3/3 | 3/3 |
| Node 五模块，从交付候选导出前端 | 24/24 | 24/24 |
| Node 五模块，当前共享工作树 | 23/24 | 23/24 |
| 模型独立 ZIP 的原有离线测试 | 5/5 | 5/5 |
| 在仓库外安装模型 Profile 后，额外复验本批的协议测试 | 6/6 | 6/6 |
| MOD-024 `model_transport`、`tool_sources+skill_release` | 两项 PASS | 两项 PASS |

工作树唯一的 Node 失败是 `app_layout_bootstrap.test.js` 的启动顺序断言。它期望先预载制造总览，工作树原有报表页启动改动跳过了这一步。在本轮改动前的前端文件上，两平台用同一测试复现了相同失败。此次累计补丁保留上个交付候选的启动行为，直接导出候选再跑相同五个模块均为 24/24。仓库检查包括 Ruff、编译和两个模块边界检查，受管源码检查为 330 文件、0 错误。Windows 的源码验证使用原生 Python，Git 元数据由 WSL Git 读取。Windows 的 FastAPI 测试客户端仍输出已有的 Starlette 弃用提示。

交付候选树为 `c5a304c933093f9e676ae3c26a28d8d65ed4c88c`，未创建提交。DIFF 从 B002 严格重放到该树，反向重放恢复完整 B002。累计 117 个交付文件，新增 26 个、修改 91 个。相对上版候选，本轮改动 31 个交付路径。模型 ZIP 为 `1.3.0`，MOD-024 发布组共 339 个成员。内网基线、依赖锁和现场安装记录沿用之前的登记。

## 实测边界

实测上游是本机 HTTP 协议服务及离线 MockTransport。未调用 DeepSeek 在线接口、公司 Qwen 或其他真实推理服务。厂内端点实际允许的工具、Thinking 配置、图像输入、分词和部署容量，需在获准的实例上验证。Gemini generateContent、Bedrock 原生协议、厂内私有网关自定义报文及只有完整非流式响应的服务不在本次适配内。上下文估算会受分词器和服务聊天模板影响，服务回报优先。维护者未指定稳定候选，本次执行定向验证。

## 管理端请求预览补充

候选树 `d555054d3b5be02529fdd4f42fb8356604a27f52` 在上述交付上更新三个管理端前端文件。发布与编辑默认折叠「请求预览」。选择档位后，预览根据所选 API Format、Thinking 声明和聊天模板展示请求中的思考参数。预览只在浏览器内计算，不读取密钥或发起探针。

Windows 和 WSL 的 Chromium 均通过 `tests/e2e/chat-context-window.spec.js`，从发布和编辑入口核对默认折叠、Responses 省略参数与 medium 档、DeepSeek 显式关闭以及 Ollama 布尔关闭。管理端 Node 定向测试 5/5。未连接公司模型服务。

## 按模型登记思考档位

候选树 `ae7f321` 的发布表单从空选开始。管理员按部署实际能力选择开放档位，取消当前默认档位会回到该接口对应的关闭或服务默认。编辑已有模型时沿用已登记选项。项目当前的 Ollama 布尔请求仅展示开关。验证使用本机协议服务，实际内网模型支持范围由现场确认。

## 按部署能力配置工程师可用档位

本轮候选树为 `b6f1e314c60e8c432117fc51d138b4854445f9c2`。B002 仍为现场基线。管理端把服务声明、工程师可选范围、工程师初始默认值分别登记。聊天中没有开放项时隐藏控件。预览菜单用于试选，后端按聊天实际使用的参数编码器生成预览。读取能力是单独发起的管理操作；Ollama 返回的 values/default 或管理员导入的同形 JSON 只进入草稿。服务不提供元数据时保留当前草稿并提示。工程师提交未开放档位时，聊天服务返回 400。

离线 Chromium 验收使用 `tests/e2e/admin-governance.spec.js` 的 E2E-ADMIN-002、`tests/e2e/chat-context-window.spec.js` 的本机协议服务、E2E-WORKFLOW-001 和员工登录模块的 Qwen 重启用例。Ollama 夹具提供低、中、高三档，管理员只开放低、高并默认高，逐档核对工程师发起的 HTTP 请求及预览，拒绝直接提交中档。另从聊天实际发送请求，对照 OpenAI Chat Completions、OpenAI Responses、Anthropic Messages 的命名档位与原生 Ollama 开关。Qwen 使用隔离登记，核对原能力、连接、发布状态和重启后的选项。开发验证没有访问厂内模型或付费服务。

两平台的定向 Python 入口为 `python -m unittest tests.test_model_compatibility tests.test_thinking_configuration tests.test_model_api_formats tests.system.test_model_governance tests.test_model_gateway_module_boundaries tests.test_model_transport_portable`，共 63 项。管理端和聊天控件 Node 回归共 11 项。独立模型包通过 `python scripts/build_portable_unit.py model_transport --output-dir <临时目录> --verify` 在仓库外验收，模型包 1.4.0 的 5 项离线用例通过。未运行稳定版本完整门。

首轮浏览器验收发现切换格式会收起已打开的预览，已修复；旧 Qwen 页面断言假定永远提供未开放的“高”控件且初选关闭，已按登记的可用项与默认 xhigh 修订。一次 WSL 重验遇到测试端口占用，使用独立端口完成验证。实机浏览器截图位于 `runtime/quality/model-reasoning-registration/{win-shots,linux-shots}/registration-engineer-preview.png`。实际公司模型支持哪些档位仍以部署配置和现场联调为准。

### 模型登记表单可读性修正

候选树 `6309061` 在上一候选上仅更新管理端 HTML、CSS、JS。Thinking 未勾选时，表单说明工程师不会看到档位菜单；开启后再展示档位、JSON 导入和工程师预览。有可选项时才请求对应的思考参数。旧后台缺少预览路由时显示版本检查提示。提供方与 API Format 的标签、选择框采用相同的行高、间距和顶端对齐方式，接口路径显示在选择框下方。

Windows 与 WSL 均通过 Chromium 的 chat-context-window 定向用例。实测两列标签顶端、选择框顶端及高度相同。首轮 WSL 捕获 4 px 行高差，统一标签行高后复验通过。实际发布页截图在 runtime/quality/model-form-clarity 的 win-shots 和 linux-shots 子目录。

候选树 `0c4046a` 将 JSON 导入区移至模型配置两栏下方，使用整行编辑器和独立按钮行。Windows 与 WSL 均通过 Chromium 用例 `JSON capability editor fits both model dialogs and keeps the import action separate`，覆盖发布、编辑、1440 与 390 像素视口、三档声明完整可见、无横向溢出、组件边界及导入结果。验证使用隔离实例，未下载模型权重。
