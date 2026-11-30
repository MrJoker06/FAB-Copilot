# MOD-026 · 独立模块演示验收

2026-11-29 在 `feat/pe-ee-duty-workspace` 实施，Git 基线为 `98c5615`。交付范围取自 MOD-024 的可安装 Profile，并复用 `memory_core` 的源码清单提供独立的 `memory_context` Profile。这里的独立运行指选定 Profile 可以在仓库外新建环境、只安装声明成员并运行示例。一个 Profile 可以组合具有运行依赖的多个逻辑模块。

CLI 入口是随制品交付的 `verify_module_release.py --demo <profile>`。演示使用同一安装器、依赖锁与文件所有权清单。JSON 记录环境、构建版本、输入、实际结果、数据来源、反例、导入文件与耗时。固定输入、复现命令、退出码和故障排查见[操作手册](../module-demo-guide.md)。

## 双平台结果

在 WSL CPython 3.11.15 x86_64 和原生 Windows CPython 3.13.5 AMD64 分别用 `scripts/build_module_release.py` 构建，再从仓库外的临时目录运行。两端均使用 MOD-024 的七个锁定 wheel，仅模型 Profile 安装这些依赖。构建 ID 分别为 `mod-026-wsl-98c5615` 和 `mod-026-windows-98c5615`。原生 Windows 构建通过构建 ID 追溯，Git 自动解析的提交字段为空。

| Profile | WSL | Windows | 关键观测 |
| --- | ---: | ---: | --- |
| `tool_sources` | 6/6 | 6/6 | Ready 与 Loop 都读得 `LOT-001` 的 25 片晶圆、24 片良品，记录 Run、Tool 调用及来源。错参、角色拒绝与预算耗尽均在准入前终止。合成 Provider 返回单条分页 DTO 及下一页标识。 |
| `skill_release` | 4/4 | 4/4 | 路由为 `capability_excursion`。Ready、Loop 各完成五项工具，必要证据 3/3，`LITHO-01` 的 40 个样本得到 Cpk 1.0。查看者五项均被拦截，来源调用为零。 |
| `model_transport` | 2/2 | 2/2 | Mock SSE 还原文本、工具参数与 7 token 用量。缺失终止标记时明确报错。 |
| `application_storage` | 3/3 | 3/3 | 独立 SQLite 结果库保存两行并逐页回读。跨用户和撤销后的回读都返回 `RESULT_UNAVAILABLE`。 |
| `memory_context` | 2/2 | 2/2 | 历史视图保留最新的设备报警信息，过滤工具正文。预算不足时只保留当前追问。 |

两端各通过 17 个场景。五个 ZIP 共 315 个唯一成员，其中 4 份 Skill 资源。新增 Profile 选取九个此前已在制品内的 Context 专属源码和共享的 `app/__init__.py`。所有演示进程的 `app.*` 均从该 Profile 的已安装成员导入，外部网络调用为零。两端机器报告保存在本地 `runtime/quality/mod-026-acceptance/{wsl,windows}/`，每个 Profile 一个 JSON。

报告包含单次安装及场景耗时。本次四个标准库 Profile 的安装分别约为 WSL 0.55–0.59 秒和 Windows 0.89–0.95 秒。模型 Profile 含 venv、pip 和离线装包，分别约 4.7 秒和 10.2 秒。耗时用于复查本次演示。

## 变更与回归

| 改动 | 验证入口 |
| --- | --- |
| 构建脚本、发布清单及现有目标锁 | `python -m unittest tests.test_module_release`，验证制品归属、Profile 成员及安装边界。 |
| 单 Profile 演示与报告 | `python -m unittest tests.test_module_release_install`，验证交付目录独立命令、上下文结果及缺少 wheelhouse 时退出码 2，另回归原组合验收。 |
| 操作手册与台账 | `python scripts/check_repository.py`、`git diff --check`，并核对操作手册命令与实际报告。 |

两个 unittest 模块在 WSL 和原生 Windows 各通过 12 项。仓库检查和两套模块边界检查通过，MOD-003 扫描 311 个文件、0 个错误。文档链接和 diff 检查通过。

首轮演示发现断言使用了错误的来源字段和路由枚举，Provider 输入也误用了分页字段。核对现有契约后修正演示，双平台重新构建并通过。演示使用既有本地合成调用、MockTransport 及隔离 SQLite。本轮的完整质量门留待稳定版本确认。完整 HTTP 应用组合、持久审计和生产来源验证按 MOD-027 或 Issue #6 验收，Checkpoint 按 MOD-020～023 验收。
