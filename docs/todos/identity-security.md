# 身份与权限 TODO

本文件仅维护未完成任务和未激活的可选候选。已完成 6 项，定义与验收见[归档](archive/identity-security.md)；[完成索引](completed.md)。

## 值班助手分阶段待办

维护者于 2026-12-06 确认[公司账号认证、部门授权与历史对话开发方案](../duty-access-control-plan.md)。下表按 P1 至 P5 串行交接，企业级产品项继续按原编号统计。阶段验收对应的源码版本见[手动更新登记](../manual-update-guide.md#更新记录)。

| 阶段与验收入口 | 待办及验收要点 | 当前状态 |
| --- | --- | --- |
| [P1 工号登录与主部门](../duty-access-control-plan.md#p1-工号登录与主部门) | 七部门十四人、前导零、拒绝、五分钟复核、注销与审计脱敏 | Windows 与 WSL 本地模拟均已通过。[验收记录](../reports/duty-employee-login-p1.md) |
| [P2 管理分权与支援](../duty-access-control-plan.md#p2-管理分权与支援) | 验证全公司按工号任命 Super Admin、部署指定首位与实名交接，以及 Admin 管辖范围、支援、审计和撤权 | Windows 与 WSL 本地模拟均已通过。[验收记录](../reports/duty-employee-permissions-p2.md) |
| [P3 对话持续授权与恢复](../duty-access-control-plan.md#p3-对话持续授权与恢复) | 验证 MOCK006 在 ET/WET 歧义澄清前零业务查询、确认后按范围取数、分别比较两部门；同名 Skill 绑定所选标识和版本。按实际依赖验收混合对话只读、历史遮蔽、权限恢复及旧数据处理 | Windows 与 WSL 本地模拟均已通过。[验收记录](../reports/duty-conversation-access-p3.md) |
| [P4 卡片目录与装配](../duty-access-control-plan.md#p4-卡片目录与装配) | 验证通用、主部门和有效支援部门的目录；共享 Tool 去重，同名 Skill 分卡；用浏览器验证目录筛选、明确入口、聊天澄清和追问。按部门预览、Tool 注册及 MD/ZIP 导入结果须与执行一致 | Windows 与 WSL 本地模拟均已通过。[验收记录](../reports/duty-capability-cards-p4.md) |
| [P5 内网联调与交接](../duty-access-control-plan.md#p5-内网联调与交接) | 实测公司账密、Oracle、个人管理员操作、故障与回退，登记现场证据 | 待现场接入 |

与 `AUTH-007`、`008`、`009`、`012`、`013` 的认证、角色、审计及会话目标有交集。公司验证协议以现场为准；本期通过按其实际范围记证，不自动完成上述产品项。工厂资料多维 ACL 和制造数据行列控制仍按 `AUTH-010`、`011` 独立跟踪。

## 企业级暂缓

- [ ] `AUTH-007` 接入 OIDC/企业 SSO，并由可信网关验证 JWT。

- [ ] `AUTH-008` 禁止客户端直接声明可信身份，将 Principal 只映射自已验证声明。

- [ ] `AUTH-009` 建立用户、工程师、知识管理员、模型管理员和平台管理员 RBAC。

- [ ] `AUTH-010` 为工厂知识和历史案例增加工厂、站点、部门、产品和密级 ACL。

- [ ] `AUTH-011` 为制造数据增加行级与列级访问控制。

- [ ] `AUTH-012` 建立登录、授权失败、权限变更和敏感下载的安全审计策略。

- [ ] `AUTH-013` 增加会话过期、令牌刷新、撤销和异常登录处置。
