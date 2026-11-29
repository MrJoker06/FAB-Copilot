# 值班助手 Playbook 迁移验收

2026-11-29，实施分支为 `feat/pe-ee-duty-workspace`，代码基线为 `98c5615`。同时保留工作树里的 MOD-026 与质量门改动。任务及阶段条件见[已评审方案](../duty-assistant-playbook-transition-plan.md)。

## A · 基线与消费者

基线在 WSL 执行 `tests.test_named_planner`、`tests.test_litho_cpk_skill`、`tests.test_duty_answer_evidence` 和 `tests.system.test_sessions_streaming.DutyChatRegressionTests`，25 项通过。以下记录取自当时的实际 Planner、策略和回归夹具。

| 旧声明 | 可复核场景 | 输出或约束 |
| --- | --- | --- |
| PB-CAPABILITY-001 | 光刻日期范围内的能力异常。Skill 各运行一次 Ready 和 Loop | 五项工具，查看者不访问来源 |
| PB-YIELD-001 | CMP 良率下降 | 区分制程范围与跨厂指标背景，保留分母约束 |
| PB-EQUIPMENT-001 | 刻蚀设备故障分析 | 设备健康、事件、传感器、影响和来源 |
| PB-FAB-001 | 查询制造改善优先级 | 有范围依据才形成跨源诊断。产品范围不可统一过滤时先澄清 |
| PB-LOT-001 | 追踪 `LOT-DUTY-001` | 保留身份、加工路由及同批次异常范围 |
| PB-SOP-001 | 查询 CMP 或刻蚀规范 | 正式知识与历史案例分开，使用来源及定位字段 |
| PB-DEFECT-001 | CMP 缺陷分布及设备关联 | Pareto、异常与设备证据。相关性只能支持假设 |
| PB-DUTY-ALARMS 与 PB-DUTY-CPK | 单台 CMP 设备按日查询 | 空记录、来源失败与部门拒绝分别呈现。班次无数据能力时，等待用户确认日期 |

运行消费者包括聊天准备阶段、光刻 Workflow、模型提示、离线与在线回答综合。读取者包括 API、流式 Trace 和持久会话。发布消费者包括 Skill／工具组合 Profile 和历史决策单元。现有回归按来源调用、范围、结果及拒绝行为核对，允许已批准的元数据迁移。 [基线回归](../duty-chat-regression-plan.md) · [原迁移记录](mod-031-validator.md)
