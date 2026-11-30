# MOD-026 模块演示操作手册

在目标机器上打开一份完整的 MOD-024 交付目录。目录内包含发布清单、五个 ZIP、安装器、验收器、演示脚本和本手册。只有模型传输需要按发布清单准备本地 wheelhouse。支持的目标解释器是 Linux/WSL CPython 3.11.15 x86_64 和原生 Windows CPython 3.13.5 AMD64。

## 构建与运行

在开发仓库中使用目标平台的解释器构建。

```bash
python scripts/build_module_release.py --output runtime/quality/mod-026-delivery --build-id mod-026-local
```

把交付目录复制到目标机器。在任意工作目录运行下列命令，每次选择一个 Profile 和一个尚未创建的工作目录。Windows PowerShell 同样可以逐行运行。路径含空格时加引号。

```bash
python -I delivery/verify_module_release.py --delivery delivery --demo tool_sources --work-dir work/tools --report reports/tools.json
python -I delivery/verify_module_release.py --delivery delivery --demo skill_release --work-dir work/skill --report reports/skill.json
python -I delivery/verify_module_release.py --delivery delivery --demo memory_context --work-dir work/context --report reports/context.json
python -I delivery/verify_module_release.py --delivery delivery --demo application_storage --work-dir work/storage --report reports/storage.json
python -I delivery/verify_module_release.py --delivery delivery --demo model_transport --work-dir work/model --report reports/model.json --wheelhouse wheelhouse
```

## 核对结果

| Profile | 职责和输入 | 可检查的结果 |
| --- | --- | --- |
| `tool_sources` | 显式 Agent 装配、Tool、Ready/Loop 执行和事件。固定 Lot `LOT-001`，一次调用预算，分析员和查看者分别执行。另用合成 Provider 查分页数据。 | Ready 和 Loop 都得到 25 片晶圆、24 片良品，标记合成来源和 Lot 范围。额外参数与角色拒绝均无已准入调用。事件包含 Run 和 Tool 调用标识。Provider 分页可检查返回字段、下一页标识及来源。 |
| `skill_release` | 光刻 Cpk 问题路由、依赖计划、Skill 加载和证据校验。使用 2026-10-01 至 2026-10-08 的固定问题。 | 查看路由、Skill／Workflow／证据策略版本、五步计划及每步来源。分析员通过 Ready 和 Loop 各获得五项结果，覆盖三项必要证据，`LITHO-01` 的 40 个样本得到 Cpk 1.0。查看者被拒绝，来源调用为零。 |
| `memory_context` | 工作记忆的历史窗口。用三条合成历史和一个追问，分别施加 40 和 1 字符的历史预算。 | 保留最近的设备报警说明，过滤工具正文。预算耗尽时历史窗口为空，追问仍完整。 |
| `application_storage` | 独立 SQLite 结果存储。按模拟租户、用户和 Session 保存两条记录，再按单条分页回读。 | 新建存储对象可读回两页，跨用户和撤销 Session 后均返回 `RESULT_UNAVAILABLE`。 |
| `model_transport` | MockTransport 流式协议。固定文本、工具参数、用量事件和结束标记，另构造缺失结束标记的流。 | 报告显示文本、工具参数及 7 个 token，未完成的流被拒绝。 |

`PASS` 表示该演示的正向和反例都符合预期。报告含交付版本、构建 ID、来源提交、解释器、已安装的导入文件、固定输入、实际返回值和耗时。耗时用于复查本次执行，生产容量按目标环境单独验证。退出码 0、1、2 分别对应 `PASS`、`FAIL`、`NOTRUN`。`offline_wheelhouse_required` 表示需提供锁定依赖，`profile_install_failed` 时可使用交付安装器按同一 Profile 重现安装错误。

本手册验收离线组件契约及合成数据。完整应用、正式认证、审计持久化和公司系统接入按相应工作包和现场清单验收。Checkpoint 恢复按 MOD-020～023 验收。
