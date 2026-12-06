# TODO 执行计划

状态核对：2026-11-17，`feat/pe-ee-duty-workspace`，起点为 `experiment/parallel-platform` 的 `dcca19f`。本文件只维护未完成任务的执行顺序与启用条件；历史阶段记录见[执行历史](execution-history.md)，已完成任务见[完成索引](completed.md)。

## 当前安排

2026-12-06 值班助手 P1 模拟登录与主部门识别、P2 个人管理员与支援授权、P3 对话持续授权与恢复，以及 P4 部门目录、注册与导入，已在 Windows 和 WSL 本地验收。P5 待公司环境联调。[P4 验收](../reports/duty-capability-cards-p4.md) · [P3 验收](../reports/duty-conversation-access-p3.md) · [阶段状态](identity-security.md#值班助手分阶段待办)

2026-11-18 用户确认：后续持续以 PE / EE 值班助手为最高优先级。GitHub #1 收尾已完成，提交 `0dbbcf6`，实现和验证见[报告](../reports/issue-1-error-standardization.md)。MOD-025 按 a→b→c→d→e 实施，接入和回归结果见[实施报告](../reports/mod-025-adapter-integration.md)。后续队列须结合值班需求确认，不自动激活其他 MOD、企业接入、Live 或 #2/#3。

2026-11-17 用户最高优先级：PE / EE 值班工作区与根目录 `display_mock_data/` 展示资料已在 `feat/pe-ee-duty-workspace`（起点 `dcca19f`）完成，并追加报表目录管理、共享上传与原案例入口合并；验收与限制见[报告](../reports/pe-ee-duty-workspace.md)。不自动启动其他 MOD 或企业级任务，产品任务统计口径不变。

文档治理和 persistence 拆分记录见[完成索引](completed.md)；当前未完成工作包按下方队列处理，不因本次归档自动激活企业级任务。

2026-11-16 单项更新：MOD-029 a～e 已完成，完整门保留基线失败；接入与限制见 [实施报告](../reports/mod-029-tool-result-access.md)，不改变其他排期。

产品未完成 45 项：用户暂缓 2、企业级暂缓 43；既有产品当前队列为 0。可选候选 4 项不计入产品主统计，唯一完整定义见分类清单：

| 候选 | 定义入口 | 启用条件 |
| --- | --- | --- |
| RAG-024 | [知识库清单](rag-knowledge.md#可选候选不一定需要) | 用户明确激活，不隐式调用评审模型 |
| AGENT-039 | [Agent 清单](agent-architecture.md#可选候选不一定需要) | 用户明确激活，并满足目标量化模型压力测试门槛 |
| REF-025、REF-026 | [可维护性清单](code-maintainability.md#可选候选不一定需要) | 不自动排期，启用前重新核对源码和相关业务依赖 |

GitHub #1～#3 记录的新需求仍由对应 Issue 维护；本次治理不重复分配产品或 MOD 编号，也不将未实现方向计入已完成任务。

## 执行规则

1. 严格按顺序一次只实现一个任务编号，不并行混合多个功能。
2. 开始前确认工作区干净，或记录经审查的脏工作树清单、明确保留用户改动；确认依赖任务已完成，并记录基线测试结果。
3. 每个任务必须包含实现、针对性测试、必要文档和对应 TODO 状态更新。
4. 一个任务一个提交，提交标题包含任务编号，例如 `feat(UX-015): add desktop visual regression`。
5. 按改动范围完成必要验证；代码阶段结束运行完整 Python 和浏览器回归。纯文档任务检查事实、链接、UTF-8/LF 和 diff，不要求应用回归。
6. 未满足任务本身的验收门槛时保持未完成；不能以方案文档完成代替代码能力完成。
7. 发现企业级依赖时先记录阻塞，不扩展本期范围。
8. 发布或标签前，依赖或 Python/FastAPI/SQLite 升级，Schema/API/认证/RAG/流式链路重大变化，或累计约 5 个 feature/fix 后，必须运行完整测试审计。

## 当前串行队列

| 顺序 | 工作包 | 当前安排 |
| --- | --- | --- |
| 后续 | MOD-027 → MOD-028 | MOD-026 的五个 Profile 双平台演示已验收。[验收报告](../reports/mod-026-module-demos.md) |
| 按需求启用 | MOD-020 → MOD-021 → MOD-022 → MOD-023 | 保持恢复链依赖；029 的 Session 级结果持久化不代表业务原子提交、Checkpoint 或恢复链完成 |

## 用户暂缓（非当前）

| 任务 | 依赖 | 后续范围 | 状态 |
|---|---|---|---|
| `QA-010` | `QA-005` 至 `QA-009`、`DEPLOY-012` | 远程 live-e2e Environment、Secret 与首次完整实测验收；本地完整 Live 已通过 | 用户暂缓，保持未完成，不阻塞本轮重构 |
| `UX-029` | `UX-012` 至 `UX-015` | 集中补齐移动视口启动和布局、无水平溢出或关键重叠、触摸交互、关键工作流、无障碍和视觉回归 | 用户暂缓，非当前队列 |

## 企业级暂缓清单

以下 43 项保持 `[ ]`，但不进入当前执行队列：

| 工作流 | 暂缓任务 |
|---|---|
| 身份与权限 | `AUTH-007` 至 `AUTH-013` |
| 企业数据 | `DATA-008` 至 `DATA-015`、`DATA-017` 至 `DATA-019` |
| 模型治理 | `MODEL-008`、`MODEL-010`、`MODEL-011`、`MODEL-012` |
| 可观测性 | `OBS-008` 至 `OBS-013` |
| RAG 与知识库 | `RAG-013`、`RAG-014`、`RAG-015`、`RAG-017`、`RAG-018`、`RAG-019`、`RAG-020` |
| 部署架构 | `DEPLOY-008`、`DEPLOY-009`、`DEPLOY-010`、`DEPLOY-011`、`DEPLOY-013`、`DEPLOY-014`、`DEPLOY-015`、`DEPLOY-018` |

重新启用企业级任务前，需要先确定身份提供方、真实数据接口、部署环境、容量指标和运维责任边界。

当前质量门记录及既有失败见[测试策略](../testing-strategy.md)；本次文档治理不更新或替代其测试结论。
