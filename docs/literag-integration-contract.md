# liteRAG 测试服务与公司知识检索接入契约

2026-12-15 · v1.0 · [离线联调记录](reports/duty-knowledge-and-handover.md)。公司接口待核对。对应[值班知识与交接改造方案](duty-knowledge-and-handover-plan.md)和[专项待办](todos/rag-knowledge.md#值班知识与交接专项)。

**验收目标**　给一名 PH 工程师和一名 ET 工程师同一个问题，两人经页面浏览、助手检索、点击引用和重开历史看到的文档，都符合各自当前权限。用相同的 FAB 客户端切到另一个合规测试地址，聊天、Tool 和渲染代码无需调整。

## 1. 已定规范与待确认部分

| 边界 | 已有依据 | 本次拟采用的方式 |
| --- | --- | --- |
| 模型到 Tool | [MOD-030](skill-tool-standardization-plan.md#2-标准依据与适用范围)、[唯一描述源](../app/tools/knowledge_search/binding.py)、[输入输出契约](../app/tools/knowledge_search/contracts.py) | 保留 `search_knowledge`。本地、模型和 MCP 视图共用描述和 JSON Schema Draft 2020-12。按项目的 Dispatcher、版本、权限、预算和错误口径执行 |
| Tool 到来源 | [MOD-025 接入方案](adapter-integration-plan.md)、[检索及目录契约](../app/knowledge/search_contracts.py)、[来源注册](../app/knowledge/search_registry.py) | 实现同一组 `FactorySearchBackend` 和 `FactoryCatalogBackend` 方法。公司和本地测试均经同一个 HTTP 适配器返回授权候选，由现有检索链路校验、重排并按 `limit` 返回 |
| HTTP 传输 | [原设计 §10.6–10.7](knowledge-base-rag-architecture.md#107-backend-与-data-service-内部接口)已列出检索与片段路径、后端签名主体、请求编号及错误形状 | 沿用路径。下文的目录补充路径、字段、凭据协作方式与限额是联调提案。实施时以 [OpenAPI 3.1.1](https://spec.openapis.org/oas/v3.1.1.html) 描述并做契约测试 |
| 工程师浏览 | 公司 RAG 团队负责网页、登录、内容与文档权限 | 同一个知识来源提供可嵌入网页和独立打开地址。网页与检索 API 可分开接通 |

目前没有公司团队签收的线上接口样例。OpenAPI 定义接口描述方式，具体检索 URL 和业务字段属于项目约定。MCP 工具格式与后端 HTTP 请求各有边界，首版不新增 MCP Server。若公司只提供 MCP 或字段不同，在来源适配层做明确映射，同一批契约用例复验，禁止修改模型参数去适配供应商。

## 2. liteRAG 的最小交付

这里的 liteRAG 指独立、轻量、可离线启动的测试服务。暂不引入特定开源 RAG 框架、向量库或生成模型。它提供实际可搜索的合成文档、可登录的页面和受控检索 API，生成回答仍由 FAB 的聊天流程负责。

- 放在开发分支的 `tests/literag/`，合成样本放在该测试目录下。复用已有 FastAPI、Uvicorn、SQLite FTS5 和标准库，独立进程只监听本机回环地址，独立临时目录建库，退出可销毁。应用运行时不能导入测试包，也不从 `display_mock_data/`、个人库、旧共享库或公司目录取数。
- 通过显式测试配置启用。FAB 与 liteRAG 使用隔离的浏览器登录态、不同主机名和独立的测试凭据。两端只放合成身份，同一主体可在两个界面分别登录。切换工号后先结束旧嵌入会话或要求重新认证，不能沿用上一人的页面。
- 网页具备 SOP / Case 切换、关键词查询、列表、详情、版本和原文定位。页面和 API 共用同一份发布状态与授权判断。UI 提供允许嵌入、拒绝嵌入及未登录三个测试场景。
- 按租户、用户有效范围、发布状态和来源类别先限定可见集，再执行文本匹配、排序及截取。采用固定语料、固定顺序的同分裁决和独立人工预期。保留两个包含同一关键词但权限不同的文档，用来发现先取前几条再过滤造成的漏召回。
- 故障场景只在测试进程的启动参数或夹具中切换。不得引入生产专用的测试请求头、特殊用户、隐藏参数或按关键词硬编码回复。

## 3. 同一次查询的两层请求

### 3.1 Tool 层

工程师提问“查一下光刻对准复核的 SOP 和历史案例”。以下是 `search_knowledge` 的业务参数示例，身份、网址、凭据及候选上限均由后端管理。

```json
{
  "query": "对准复核",
  "limit": 5,
  "process_step": "LITHO",
  "source_types": ["knowledge", "case"]
}
```

- 沿用 `query`、`limit`、`process_step`、`equipment_id`、`defect_type`、`source_types`。仅 `query` 必填，`limit` 默认 5，范围 1～10。无检索词按现有规则不访问来源，不能声称已查询。未知参数、伪造主体、空来源数组和重复来源拒绝。
- 个人库退役后，省略 `source_types` 时仅查询 `knowledge` 和 `case`。明确传入 `personal` 含混合列表均拒绝。通识预取仍可按单一来源分次请求。移除枚举值属于不兼容变更，须评审版本和依赖，不能沿用旧版本冒充原契约。
- 复用 [prepare_search](../app/tools/knowledge_search/contracts.py) 生成 `FactorySearchRequest`。示例采用无额外别名命中的夹具，`raw_query` 包含解析后的制程关键词。Tool 返回数与来源候选数分开，现有候选上限为 `max(30, limit × 5)`，最多 50。制程、设备和缺陷是检索条件，不授予部门权限。

### 3.2 服务层

建议通过 `POST /internal/v1/knowledge/retrieval` 发送 UTF-8 JSON。服务端按 [Bearer 请求头规范](https://www.rfc-editor.org/rfc/rfc6750.html#section-2.1) 传短时、限受众的用户委托凭据，附 `X-Request-ID`。生产仅允许受信 HTTPS 服务。离线回环使用独立合成凭据，绝不复用生产令牌、FAB 登录 Cookie、模型 Key 或用户密码。

```http
POST /internal/v1/knowledge/retrieval HTTP/1.1
Host: rag.example.invalid
Authorization: Bearer <delegated-token>
Content-Type: application/json
Accept: application/json
X-Request-ID: req-demo-001
```

```json
{
  "raw_query": "对准复核 LITHO",
  "inferred_filters": {
    "process_step": "LITHO",
    "equipment_id": null,
    "defect_type": null
  },
  "candidate_limit": 30,
  "source_types": ["knowledge", "case"]
}
```

请求体按既有 `FactorySearchRequest` 限定四项。检索词非空，候选数为 1～50 的整数，来源为不重复的非空子集。服务端确认可信签发方、受众、有效期、租户和用户，按当前有效授权与资料 ACL 取交集。正式签发方式、身份字段映射及撤权时效待公司确认。测试服务用受控测试签发方和可撤销的合成主体，不能信任前端填的工号或部门。只有共享服务账号且不能按人过滤时，禁止开放受限资料。

### 3.3 候选响应

下例是服务返回的候选，尚未经 FAB 排序和证据判断。所有编号和内容均为合成示例。

```json
{
  "request_id": "req-demo-001",
  "candidates": [
    {
      "source_type": "knowledge",
      "reference_id": "KB-101",
      "chunk_id": 101,
      "source": "SOP-PH-01",
      "title": "对准复核记录要求",
      "section": "复核字段",
      "page_number": 2,
      "version": "3",
      "status": "Active",
      "process_steps": "LITHO",
      "excerpt": "对准复核记录应包含量测时间和复核人。"
    },
    {
      "source_type": "case",
      "reference_id": "CASE-201",
      "case_id": "CASE-201",
      "source": "历史案例库",
      "title": "对准复核交班记录",
      "version": "1",
      "case_status": "Validated",
      "process_step": "LITHO",
      "excerpt": "本例交接时补充了缺失的量测时间。"
    }
  ]
}
```

1. `request_id` 对应本次请求。候选数不得超过 `candidate_limit`。每项须有稳定来源、引用 ID、标题、版本和非空摘录。文档必须为 `Active` 且有正整数 `chunk_id`，案例必须为 `Validated` 且有稳定 `case_id`。有页码或段落时保留定位。缺失状态、混入未请求来源、身份不符、非有限分数及同一引用对应不同内容按契约失败处理。
2. 原生编号与 FAB 格式不一致时，由来源方返回稳定映射，或由适配器维护可追溯、按来源隔离的映射。禁止以结果位置或截断字符串充当 ID。旧引用没有可信来源和版本时不能在新服务中碰巧命中同号文档。
3. 复用 [Handler](../app/tools/knowledge_search/handler.py) 生成带 `retrieval` 的最终数组和 `ToolResult`。保留 `lexical_rank`、`final_score`、`confidence`、`selection_reason`、`filters` 的既有语义。服务端候选响应与模型可见结果分别验证。不得把未经核对的回答全文当成 SOP 证据。

## 4. 目录、详情与回看

现有实名非 SQLite 路径还会通过 [factory_reference_allowed](../app/knowledge/search_contracts.py) 验证证据。只实现检索 POST 无法通过完整验收。目录能力供已有 API、引用点击和历史复核使用，iframe 自己的 DOM 不承担鉴权。

| Adapter 方法 | liteRAG 拟实现的 HTTP 接口 | 关键响应约束 |
| --- | --- | --- |
| `defect_aliases` | `GET /internal/v1/knowledge/aliases` | 缺陷名到字符串列表。允许合法空映射，异常不能伪装为空字典 |
| `search` | `POST /internal/v1/knowledge/retrieval` | 遵守第 3 节，按有效主体和来源查询 |
| `list_knowledge_documents` | `GET /internal/v1/knowledge/documents` | 授权集合中的 Active 文档，含 `source`、`first_chunk_id` |
| `get_knowledge_document` | `GET /internal/v1/knowledge/chunks/{chunk_id}` | `selected_chunk_id` 和 `document.chunk_id` 均匹配请求。文档 Active，非空 `chunks` 含所选片段，来源一致且 `content` 为文本 |
| `list_historical_cases` | `GET /internal/v1/knowledge/cases` | 只列授权且 Validated 的案例 |
| `get_historical_case` | `GET /internal/v1/knowledge/cases/{case_id}` | 返回同一 `case_id` 的 Validated 记录，保留可供核对的案例详情 |

目录成功返回对应数组，详情返回对象，别名返回映射，均回传 `X-Request-ID`。受限或不存在的详情统一 404，经适配器映射为不可读。公司若用不同路径、批量权限接口或分页目录，只在适配器内转换并验证等价性。没有证据复核能力时，先开放已授权的页面浏览，不启用受限资料问答。

工程师点引用时由后端按当前身份、来源、ID、版本复核，再使用已登记基址生成对应网页定位。详情停用、撤权或旧版本不可得时显示不可复核，不用新版替代。引用、卸载快照、历史预览和继续对话必须共用该约束。服务返回的任意 URL 不能成为浏览器跳转地址。

## 5. 失败与预算

建议错误沿用原设计的四字段，服务层和 FAB Tool 层分别记录状态。以下为合成示例。

```json
{
  "error_code": "KNOWLEDGE_UNAVAILABLE",
  "detail": "知识服务暂不可用",
  "retryable": true,
  "request_id": "req-demo-002"
}
```

| 情况 | 要求 |
| --- | --- |
| 有效检索 200 且 `candidates: []` | 成功空结果，只说“当前可见范围未命中”。仅已有规则允许的一般知识问题可明确披露后补充通用知识 |
| 本地参数错误或无权调用 | `INVALID_ARGUMENTS` 或授权拒绝，来源调用为零。服务收到非法请求返回 400/422 |
| 401、403 | 区分技术凭据失效和用户无权。前者提示服务认证异常，后者按授权拒绝，均不得编造可见内容 |
| 404 详情、失去权限、引用失效 | 统一不可访问，不展示受限标题、摘要、原文或存在性，不能仅移除链接继续引用正文 |
| 429、5xx、响应损坏、超时或取消 | 依[错误码参考](error-code-reference.md)区分来源故障、`SOURCE_TIMEOUT`、取消及结果契约错误。不得改为“查无记录”，不得切到本地或模型猜测 |

沿用现有 Tool 和整轮时限，检索、别名和详情复核共享剩余时间及调用预算。测试要记录真实 HTTP 次数和耗时，包含多候选详情复核。首版不自动重试，不以并行请求绕过预算。超限按失败或已核实的部分来源明确披露。只记录请求编号、来源类别、耗时、数量及脱敏错误，不写凭据或原文。

## 6. 固定验收样本

| 编号 | 预置与操作 | 独立预期 |
| --- | --- | --- |
| L1 | PH 发布 `KB-101` 与 `CASE-201`，ET 发布同关键词的 `KB-102`，另有通用 `KB-100` 只含“交班须知”。用第 3 节参数查询 | PH 只见 101、201。ET 只见 102。两人查“交班须知”都能打开 100。无个人来源或另一部门标题 |
| L2 | 同词增加未生效文档、未验证案例及另一租户的高分记录，分别限定知识或案例并压到一个候选 | 先授权和过滤，再截取。正确来源仍可命中。正文、引用、数量与分页均无越权内容 |
| L3 | 问“对准复核记录应包含什么”，同时核对实际网络请求、聊天流式终态和引用 | 回答含量测时间、复核人，定位到 `KB-101` 第 2 页第 3 版。不得以案例替代 SOP 或声称已完成真实现场复核 |
| L4 | 零匹配、身份过期、服务拒绝、超时、错 ID、版本冲突、缺目录方法逐项注入 | 空、拒绝和故障可分辨，无错误来源注入，无演示回退。FAB 本地拒绝时来源调用为零。RAG 服务拒绝时有请求但无文档内容返回 |
| L5 | 同轮检索后撤权，再打开原文、历史、保存结果及重试。换账号后重开浏览器页面 | 撤权后不可回读，旧会话沿用持续授权。新账号不继承旧身份或文档，允许的其他功能正常 |
| L6 | 换第二个隔离地址，采用相同契约和不同文档版本，关闭原服务 | 仅新地址有请求，原版本能否复核据实显示。移除测试目录后正式应用仍能启动，生产配置不会自动连接 liteRAG |

交付证据应含固定输入、期望引用集合、脱敏请求响应、错误和权限对照、页面截图与双平台运行记录。此处全部是待验收用例。通过这组测试只能证明接口及本地行为，不能证明公司召回质量、内网认证或视觉模型效果。
