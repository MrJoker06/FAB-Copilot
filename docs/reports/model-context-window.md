# 聊天上下文窗口与模型登记验收记录

2026-12-09 在开发分支 `feat/pe-ee-duty-workspace` 完成定向验收。开发起点为 `7173e6f`，内网安装基线为 B002。可重放的交付候选树与文件清单见[根目录 DIFF](../../DIFF)，现场安装步骤见[内网手动更新手册](../manual-update-guide.md)。

此页记录首版上下文窗口。后续版本使用发送区圆环，并加入三种原生服务协议。当前显示与接入方式见[模型 API 与圆环验收记录](model-api-format-and-context-ring.md)。

## 工程师看到的读数

管理端「模型目录 → 发布模型 / 编辑能力」分别登记模型标称上限和当前部署窗口，单位都是 tokens。两个字段各自可留空。只填部署窗口就能生效。只填标称上限时，工程师可以在详情查看它，应用继续按已有历史和工具预算工作。窗口超出标称上限的表单提交会被拒绝。历史本地配置若两个数倒挂，网关和前端均使用较小值，并在详情显示生效上限。

在用户端发送消息后，输入框下方显示这一轮**最后一次模型请求的输入 tokens**。一次值班分析可能调用模型多次，各次请求可能重复携带相同历史。展示单次输入能回答“送给这次模型的内容占窗口多少”。例如测试服务分别回报输入 1,240、输出 17、总计 1,257，部署窗口 80,000 时，读数为 **1.6% · 服务回报 1,240**。草稿、累计账单、输出与预留的生成空间各有不同口径。

| 条件 | 工程师看到的内容 |
| --- | --- |
| 服务在流中回报有效的 `usage.prompt_tokens` | 显示“服务回报”，用输入数计算占比 |
| 服务未回报输入，实际发送的内容可以估算 | 显示“估算”。文本按请求序列化后的字符估算，计入消息、工具定义和调用参数，实际分词会因模型和模板而异 |
| 部署窗口未知 | 显示“窗口未配置”。有可用的输入数时仍显示，隐藏百分比和进度条 |
| 新会话、确定性回答、模型或配置已切换 | 清除早先的读数。匹配当前模型和配置版本的历史结果可在重新打开会话时恢复 |
| 模型设置暂时取不到 | 显示“模型配置暂不可用”。恢复连接后再读取当前设置 |

## 请求如何受窗口约束

`app/model_gateway/registry.py` 从所选模型的实际声明生成同一份窗口配置，供聊天 API 和模型连接读取。沿用数据库及已有本地模型文件的读取优先级。旧客户端未提交窗口字段时保留原值，显式清空可取消。此次使用现有能力 JSON，无数据库结构迁移。管理表单保存仍保留本地 Qwen 思考方言、档位和配置文件里的扩展字段。

`app/model_gateway/context_window.py` 在聊天模板适配后、HTTP 发送前处理请求。按估算的输入及生成空间，优先移除更早的普通问答，保留必要指令、最新问题和带调用 ID 的工具证据。已有输出预算在空间允许时保留，必要时压到剩余空间。当前内容本身已超过窗口时返回 `MODEL_CONTEXT_WINDOW`。估算存在误差，推理服务仍以自身分词和实例配置决定能否接受请求。目前按窗口裁剪的是文本聊天。已配置窗口但含无法估算的原生图片等非文本消息时，网关给出明确原因，图片 token 及视觉推理未做现场验收。

同步和流式聊天均从本次调用获取读数。同时发送的会话各自收集结果。工程师页面在管理端修改、页面重新获得焦点以及发送前重新检查配置，同浏览器的管理页保存会通知当前页面，其他设备打开的可见页面也会定期刷新。迟到的旧模型结果须匹配当前会话、模型和配置版本。

## 本地推理服务的适用范围

在管理端选择 `openai-compatible`，填写服务的 API Base URL、服务实际接受的模型标识及相应的凭据。网关向该地址追加 `/chat/completions`。模型标识可以自定义，部署窗口由操作员登记。现有登记项无需重新发布。后台保存窗口不会修改上游服务的启动参数或加载模型。

| 服务 | 现场从哪里确认窗口 | 本轮证据 |
| --- | --- | --- |
| vLLM | 确认服务的 `--max-model-len`，该参数包含输入和输出。[引擎参数](https://docs.vllm.ai/en/stable/configuration/engine_args/) 、[在线服务](https://docs.vllm.ai/en/stable/serving/online_serving/) | 核对官方 Chat Completions 接口，未运行该引擎 |
| llama.cpp | 确认目标实例分给单个 slot 的 `n_ctx`。多 slot 部署尤其需要核对。[llama-server 文档](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) | 核对官方协议及 slot 字段，未运行该引擎 |
| Ollama | 查看已加载模型的 `ollama ps` 及服务设置。[上下文设置](https://docs.ollama.com/context-length)、[OpenAI 兼容接口](https://docs.ollama.com/api/openai-compatibility) | 本机服务实查版本 0.40.21，已安装和已加载模型列表均为空。未下载模型或运行推理 |
| LM Studio | 管理 API 分别提供 `max_context_length` 和加载实例的 `config.context_length`。[模型清单](https://lmstudio.ai/docs/developer/rest/list)、[聊天接口](https://lmstudio.ai/docs/developer/openai-compat/chat-completions) | 核对官方协议和两个不同字段，未运行该引擎 |
| SGLang | 运维提供当前服务的上下文长度及对外模型名。[OpenAI 聊天接口](https://docs.sglang.io/docs/basic_usage/openai_api_completions) | 核对流式 Chat Completions 和自定义模型名，未运行该引擎 |

实测上游为监听回环地址的 HTTP 测试服务，按协议返回流式文本及可选的 usage 尾帧。它验证了应用解码和展示，并提供可核对的计数，未测厂商模型的分词精度、实际 KV 容量、硬件性能或公司 Qwen 推理。

## 定向复验

以下 `python` 在 Windows 使用 `.venv-win/Scripts/python.exe`，在 WSL 使用 `.venv-linux/bin/python`。浏览器测试服务通过 PATH 使用同一平台的解释器。

| 入口 | Windows | WSL |
| --- | --- | --- |
| `python -B -m unittest tests.test_chat_context_window tests.test_model_gateway_module_boundaries tests.test_model_capabilities tests.test_model_gateway_port tests.system.test_model_governance` | 55/55 | 55/55 |
| `node --test tests/admin_model_governance.test.js tests/app_sessions_chat.test.js tests/model_capabilities.test.js tests/thinking_control.test.js` | 19/19 | 19/19 |
| Playwright 真实入口，命令见下方 | Chromium 3/3 | Chromium 3/3 |
| `python scripts/build_portable_unit.py model_transport --output-dir <out> --verify` | 1.2.0，5/5 | 1.2.0，5/5 |
| `python scripts/build_module_release.py --build-id context-window-review --output <delivery>` | 5 个分档、337 个成员 | 5 个分档、337 个成员 |
| 在仓库外用 `python -I <delivery>/verify_module_release.py --delivery <delivery> --wheelhouse <wheels> --work-dir <fresh> --report <report.json>` | `model_transport` 与 `tool_sources+skill_release` 均 PASS | 同左 |

```bash
node node_modules/@playwright/test/cli.js test tests/e2e/chat-context-window.spec.js tests/e2e/admin-governance.spec.js tests/e2e/employee-login.spec.js --grep "E2E-ADMIN-002|a custom deployment|local Qwen registration" --reporter=line
```

浏览器验收从管理页发布自定义模型、配置本地测试连接，再从工程师聊天实际发送。核对服务回报 1,240、同步接口返回相同输入数、刷新可恢复读数，将部署窗口从 80,000 改到 32,768 后旧值清除，省略 usage 时显示估算。再将窗口设为 64，实际聊天 API 拒绝超限输入，模型服务收到的请求增量为零。在管理页清空部署窗口后，标称值 131,072 仍可查看，百分比隐藏。另两项覆盖既有模型发布、探针与重新发布，以及测试实例重启后的 Qwen 登记和工程师可选思考档位。

两个平台各检查桌面 1440 × 900 和窄屏 390 × 844，实际带入开班附件，确认附件、输入框、上下文详情及发送按钮均可见且互不覆盖，管理窗口的两个数字输入在窄屏变成单列。截图在 `runtime/quality/context-window-review/screens/`（Windows）及 `screens-wsl/`，文件名为 `chat-desktop.png`、`chat-narrow.png`、`admin-desktop.png`、`admin-narrow.png`。设置环境变量 `FAB_CONTEXT_SCREENSHOTS` 可重建截图。

最初的浏览器用例在页面初始化前点击模型按钮，随后在窄屏滚动到聊天前断言发送按钮在视口中。验收脚本已改为等待页面就绪，并按实际堆叠布局滚动到聊天输入区。后续双平台通过，无跳过或放宽布局断言。本轮按日常开发策略执行定向验证，稳定版 full 门及真实公司服务留待授权验收。

两平台的既有模型发布回归还发现，初版前端在未填写窗口时也发送了两个 `null` 字段，改变了既有发布请求的字段集合。现已改为只发送实际设置变化，显式清空此前配置的值时才发送 `null`。原发布用例的断言保持原样，最终在两平台与新用例一同通过。

## 仓库与交付核对

- 两平台的静态检查和边界检查通过，MOD-003 报告 328 个 Python 文件、0 错误。工作树的 Git 元数据使用 WSL 路径。Windows 原生 Git 直接执行 `ls-files` 返回 128，随后用 WSL Git 枚举文件、Windows Python 执行 `check_hygiene` 和 `run_static` 通过。WSL 直接运行 `python scripts/check_repository.py`、两个边界检查器和 `git diff --check` 通过。
- 上一版累计补丁在 B002 上重放后，`app` 和 `frontend` 子树与旧表头完全相同。旧表头登记的完整树是 `388b468`，仅用补丁正文实际重建的树为 `a5f2c1a`。本次以可复现的正文为基础，合入本批 20 个交付路径，再直接比较 B002 与新树 `fcc0c5eea68c831683e095c32be33dd0126b9db3`。用另一份空 Git 索引严格重放得到同一目标树，反向重放恢复完整 B002。开发分支中其余在制修改未并入这份交付。
- 另外从该候选树导出源码和构建输入，在两个平台的仓库外临时目录各重建一次。首次准备目录时漏带独立包冒烟测试及 MOD-024 自带的演示指南，补齐候选树里的原文件后，两端 `model_transport-1.2.0.zip` 均通过 5 项冒烟，五个分档均通过清单核验。全新环境的离线安装报告分别存于 `runtime/quality/context-window-review/windows-candidate-offline.json` 和 `linux-candidate-offline.json`。
