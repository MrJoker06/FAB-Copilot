# RAG 与知识库 TODO

本文件维护值班知识与交接专项、未完成产品任务和未激活的可选候选。产品任务已完成 16 项，定义与验收见[归档](archive/rag-knowledge.md)和[完成索引](completed.md)。

## 值班知识与交接专项

2026-12-15 · [改造方案 v1.0](../duty-knowledge-and-handover-plan.md)已获准实施。[liteRAG 契约](../literag-integration-contract.md) · [执行顺序](execution-plan.md#值班知识与交接执行顺序)。[源码 d1e9c698 与交付树 5ca327e7 验收记录](../reports/duty-knowledge-and-handover.md) · [内网更新与回退](../manual-update-guide.md#2026-12-15-值班知识与交接候选)。本表为专项状态的唯一记录，按离线和现场分别验收。每项须附实际版本、验证结果与遗留问题。

| 阶段与详细设计 | 工作项 | 最小签收证据 | 状态 |
| --- | --- | --- | --- |
| [DK-01](../duty-knowledge-and-handover-plan.md#dk-01-冻结边界和样例) | 冻结接口、合成身份、历史及旧数据夹具 | OpenAPI 与 Tool 契约对应，改前行为和独立预期可复现 | 离线通过，含 DK-06 旧库与历史夹具 |
| [DK-02](../duty-knowledge-and-handover-plan.md#dk-02-独立-literag) | 独立 liteRAG 网页与检索服务 | 真实本地 HTTP、按人过滤、目录和详情一致，换语料可查到新内容，断开不影响主应用 | 离线通过，含双服务换源、停服与独立重启 |
| [DK-03](../duty-knowledge-and-handover-plan.md#dk-03-sop-与历史案例页面) | iframe 优先、独立打开、后台配置 | 两种屏宽，正常与拒绝嵌入、未登录、换人、后退和不可信消息均验证 | 离线通过，厂内登录待 DK-10 |
| [DK-04](../duty-knowledge-and-handover-plan.md#dk-04-公司知识-tool) | 复用 search_knowledge 对接同一来源 | [L1～L6](../literag-integration-contract.md#6-固定验收样本)经同步、流式、引用与撤权回看，空结果、异常和无权分开 | 离线分层验证，含同步、流式、错版、断服、撤权与分页。现场身份待 DK-10 |
| [DK-05](../duty-knowledge-and-handover-plan.md#dk-05-聊天图片与真实视觉能力) | 个人聊天附件、模型图片块和上下文预算 | 粘贴、上传、追问、隔离、幂等、超限和禁止外发。离线只签协议，真实看图留给 DK-10 | 离线协议和 UI 通过，真实模型待 DK-10 |
| [DK-06](../duty-knowledge-and-handover-plan.md#dk-06-个人知识库退役与共享资料保护) | 拆共享处理，退出个人 UI、API、检索、索引及启动恢复 | 旧数据无写入，旧任务不恢复，新实例不建个人库，普通会话与共享资料不回归 | 离线通过，旧 API 保留停用响应。现场资料未操作 |
| [DK-07](../duty-knowledge-and-handover-plan.md#dk-07-部门值班留言板) | 工号独立，部门共享，回复、接手、交接、解决 | 两人协作、并发接手、独立已读、跨班与调岗可复核，越权读取为零 | 离线通过，含调岗后复核、并发接手和跨午夜 |
| [DK-08](../duty-knowledge-and-handover-plan.md#dk-08-开班与助手联动) | 开班待跟进和只读留言 Tool | 页面与助手同一事项只计一次，区分留言与现场事实，不共享私聊、不自动发布 | 离线通过。混合提问只列留言与未核实项，不自动并查 |
| [DK-09](../duty-knowledge-and-handover-plan.md#dk-09-离线集成与依赖收敛) | 双平台定向集成、基础安装与 OCR 扩展、制品及回退 | 无 OCR 启动、原文保全、完整包独立实测、正式运行不依赖测试服务，分别留证 | 双平台离线组合与重启通过。原 Windows Conda 3.11 故障未复验 |
| [DK-10](../duty-knowledge-and-handover-plan.md#dk-10-公司联调与切换) | 公司浏览与检索、视觉盲测、旧资料对账和受控切换 | 真实权限与版本、换人退出、模型读图、旧资料接收和回退分别签收 | 需现场授权 |

专项不计入既有产品、OPTIONAL、MOD 或 FAB 数据专项。RAG-013～015、017～019 涉及的自建知识服务能力待按公司分工复核，继续暂缓。RAG-020 与 AUTH-010 的现场权限要求仍须独立验收。不得因 liteRAG 通过而关闭既有任务，勿自动启动 Ragas 或推进 B002。

## 企业级暂缓

- [ ] `RAG-013` 迁移到 PostgreSQL/pgvector，并引入多语种 Embedding 与 HNSW。

- [ ] `RAG-014` 将原始文件迁移到 MinIO 或兼容 S3 的对象存储。

- [ ] `RAG-015` 将解析、分块、向量化和删除迁移到异步 Worker。

- [ ] `RAG-017` 支持大文件分片和预签名上传。

- [ ] `RAG-018` 达到数据量阈值后引入 OpenSearch 与 Qdrant 的混合检索。

- [ ] `RAG-019` 增加独立 Retrieval Service、RRF、去重、重排和来源配额。

- [ ] `RAG-020` 为工厂知识与案例实现 ACL 过滤，并保证过滤发生在召回阶段。

## 可选候选（不一定需要）

- `RAG-024` `OPTIONAL`：评估是否接入 Ragas 体系。保留现有确定性 Hit Rate、MRR、Source Coverage、Forbidden Hits、ACL 与引用页码门；候选增加 Context Precision/Recall、Faithfulness/Response Groundedness、Answer Relevancy、Factual Correctness、Noise Sensitivity。评审模型和 embedding 必须固定并显式配置，禁止隐式联网；先仅观察报告，稳定后才可成为阻断门。只有后续需求明确激活时才执行、计数和排期。
