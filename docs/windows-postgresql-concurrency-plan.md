# Windows 多用户并发写入与 PostgreSQL 试点

**原生 Windows 本地试点已验收。** 适用于 PE / EE 值班助手。试点验证原生 Windows 上多人同时写入时，PostgreSQL 能否改善会话与 Agent 运行记录的吞吐、写入等待和尾延迟。

## 范围与环境

- 目标环境为原生 Windows。应用用 PowerShell 和 Windows Python 启动，数据库使用隔离的原生 Windows PostgreSQL 实例。验收使用合成用户、会话、工具结果和可控的本地模型接口夹具。
- 首批迁移会话、用户与助手消息、Agent 运行和其关联记录。先核对当前持久化入口及共享事务关系，按完整业务流程划定存储边界。
- 工具结果及 Lot 快照、个人上传、历史知识、模型与能力目录放在本次迁移范围之外。工具结果和个人上传可作为混合负载，查看首批迁移后剩余的瓶颈。pgvector 和语义检索沿用独立的 [RAG-013](todos/rag-knowledge.md)。
- 保留现有 SQLite 启动路径供对照和回退。企业部署阶段另行核对主机、安装策略和真实容量。本地验收记录明确注明模拟数据和负载。

## 执行清单

- [x] **盘点写入和建立基线。** 记录会话创建、消息持久化、运行轨迹与来源记录的写入点和事务边界。用原生 Windows 依次测试 1、5、10、20 个并发请求，分开运行独立会话、同一会话不同消息、同一请求重试、聊天与结果保存并行等场景。并发梯度用于探索，目标负载待确认。
- [x] **实现 PostgreSQL 存储。** 为首批范围增加建表与版本迁移、后端配置和适配器。使用有上限的连接池和短事务。等待模型生成及流式输出期间释放连接。用数据库约束保障请求去重，保留租户与会话归属、消息顺序、运行与来源关联以及会话删除语义。
- [x] **演练导入、切换与回退。** 从 SQLite 一致快照导入空库，保留标识和关联。核对源与目标的行数、关系、顺序和代表性完整会话。重复导入以及中断后重跑时保留已写入的有效数据。演练切换前停写、切换后的恢复，并记录新增写入的保留或回迁方法。
- [x] **执行同条件对照压测。** 固定 Windows 主机、Python 环境、合成数据规模、模型夹具延时、请求组合及测量窗口。报告每档的成功吞吐、端到端与持久化 p95/p99、写入失败和超时、锁等待及 PostgreSQL 连接池排队。记录运行次数和样本量，区分独立会话与同一会话的竞争。
- [x] **交付 Windows 离线演练。** 固定数据库和 Python 驱动版本，准备离线安装依赖、建库与导入脚本，以及 PowerShell 启停、压测、备份和恢复步骤。在干净的原生 Windows 测试环境复跑。

## 验收标准与交付

| 验收项 | 通过条件 |
| --- | --- |
| 数据正确性 | 已确认写入的消息和运行记录完整，重复提交不产生重复数据。会话顺序、关联和归属正确，跨用户读写被拒绝。失败和重试在接口上有明确、可核对的结果。 |
| 并发与性能 | 两个后端在相同模拟条件下产生可复现的对照结果。报告指出开始排队的并发档位、长尾耗时和主要瓶颈。结合确认后的目标负载，形成继续使用 SQLite 或切换 PostgreSQL 的决定。 |
| 迁移与恢复 | 能从一致快照迁入空库并读取完整历史。重复导入和中断重跑通过。可恢复备份，并能演练切换后新增写入的保留或回迁。 |
| Windows 复现 | 另一位开发者可以按 PowerShell 操作说明复跑定向测试和对照压测。按项目测试策略覆盖受影响的 HTTP、流式、持久化、重试和权限链路。 |

交付 PostgreSQL 存储适配器、建表与数据迁移脚本、合成数据压测脚本、Windows 操作说明和对照报告。报告用实测结果说明是否切换默认后端，以及是否扩大迁移范围。

现有写入路径、存储与验证约定见 [会话存储](../app/conversation/sessions.py)、[运行存储分离报告](reports/issue-2-runtime-storage-separation.md)、[测试策略](testing-strategy.md)和[模块交付说明](module-portability.md)。

## 实施基线与追溯

对应 GitHub Issue #5，基线 `24cbbaa`。主路径为 `app/conversation/sessions.py`、`app/conversation/result_lifecycle.py`、`app/persistence/execution_store.py` 和管理端运行统计。使用显式配置接入独立 PostgreSQL 运行状态库，默认依旧为 SQLite。两类后端复用本地聊天建会话、写消息、审计、追踪和会话删除逻辑。

覆盖会话、消息、Agent 运行、执行计划和步骤、工具调用轨迹、消息引用、结果删除意图。模型目录及各业务数据库仍留原处。部署时由操作者显式初始化目标，使用一致源快照执行迁移和核对，再启用应用配置。试点回退以分别保留两个后端状态、停写和迁出新增状态为基础。

## Windows 原生复现

使用原生 Windows PostgreSQL 17.12 和 Windows Python 3.13.5。以下命令从仓库根目录执行。下载和准备依赖在可联网的开发环境完成，随后可携带 PostgreSQL ZIP、项目常规 Windows 依赖和下列 wheel 到离线机器。验证使用当前 Windows 主机中新建的隔离数据库、独立测试状态和本地模型夹具。

```powershell
$python = '.\.venv-win\Scripts\python.exe'
$wheelhouse = 'runtime/quality/postgres-wheelhouse'
$pilotDeps = @('psycopg[binary,pool]==3.3.9', 'psycopg-pool==3.3.3',
               'typing-extensions==4.16.0', 'tzdata==2026.6')
& $python -m pip download --only-binary=:all: -d $wheelhouse $pilotDeps
& $python -m pip install --no-index --find-links $wheelhouse $pilotDeps
```

在独立工作目录解压 PostgreSQL 原生二进制，使用 `initdb -D <trial-data-dir> --auth=scram-sha-256 -U <trial-user> --pwfile=<local-password-file> --encoding=UTF8`。试点配置只监听环回地址并选择空闲端口。用 `pg_ctl start -D <trial-data-dir> -l <local-log> -w` 启动，`createdb` 创建独立目标库。凭证由 PostgreSQL 客户端的本地密码文件或临时环境变量提供。卸载时使用 `pg_ctl stop -D <trial-data-dir> -m fast -w`。

```powershell
# Windows SQLite 基线。先清除本进程的试点 DSN。
Remove-Item Env:FAB_AGENT_STATE_POSTGRESQL_DSN -ErrorAction SilentlyContinue
& $python scripts/evaluate_agent_state_concurrency.py sqlite --repeats 2 --rounds 1 --output runtime/quality/sqlite-pilot.json

# Windows PostgreSQL。
$env:FAB_AGENT_STATE_POSTGRESQL_DSN = 'host=127.0.0.1 port=<port> dbname=<trial-db> user=<trial-user>'
& $python scripts/migrate_agent_state_postgres.py initialize
$env:FAB_POSTGRES_PILOT_TEST_DSN = $env:FAB_AGENT_STATE_POSTGRESQL_DSN
& $python -m unittest tests.test_postgres_agent_state
Remove-Item Env:FAB_POSTGRES_PILOT_TEST_DSN
& $python scripts/evaluate_agent_state_concurrency.py postgres --repeats 2 --rounds 1 --output runtime/quality/postgres-pilot.json
```

切换演练先停写并保留 SQLite、独立 Tool 结果库和 PostgreSQL 备份。初始化空目标库后，用 `scripts/migrate_agent_state_postgres.py import-sqlite --snapshot <sqlite-backup>` 导入一致快照，核对每张表的新增与保留计数，再带试点 DSN 用 `run.bat` 启动。对照重新打开代表性会话、审计和结果引用。

回退同样先停写。使用 `export-sqlite --template <current-sqlite-state> --destination <new-file>` 导出。模板采用当前 SQLite 状态库的快照，保留试点期间仍在 SQLite 中更新的模型目录等数据。校验副本后，从同一个实例启动。在 PowerShell 进程中将 `FAB_AGENT_DATABASE_PATH` 设为导出文件的绝对路径，并将 `FAB_AGENT_STATE_POSTGRESQL_DSN` 设为单个空格，使应用读取到空 DSN 并覆盖 `.env` 中可能存在的配置。启动器继续使用该实例的 Tool 结果库和个人库。

```powershell
$env:FAB_AGENT_DATABASE_PATH = '<导出文件的绝对路径>'
$env:FAB_AGENT_STATE_POSTGRESQL_DSN = ' '
.\run.bat
```

保留两端原件及单独的 Tool 结果库。原生 PostgreSQL 备份用 `pg_dump -Fc -f <dump> <trial-db>`，恢复使用 `pg_restore --exit-on-error -d <fresh-db> <dump>`，再核对消息、运行和关联。

## 试点实测与结论

两端各成功 288/288，请求组合为四种场景各在 1、5、10、20 并发下跑两轮。每轮使用真实 ASGI 应用入口和固定 8 ms 的模型夹具。下表按 Windows 原生同一主机上的两次调度统计，各行用 `SQLite → PostgreSQL` 表达。端到端含应用调度、传输适配和存储，持久化列统计单次连接上下文。

| 场景 | 并发 | 成功请求每秒 | HTTP p95 / p99（ms） | 持久化 p95 / p99（ms） |
| --- | ---: | ---: | ---: | ---: |
| 独立会话 | 1 | 1.75 → 7.27 | 596.8 / 596.8 → 138.0 / 138.0 | 54.8 / 55.8 → 6.6 / 8.1 |
| 独立会话 | 5 | 1.82 → 9.29 | 2947.5 / 2947.5 → 537.1 / 537.1 | 59.6 / 65.8 → 6.2 / 6.9 |
| 独立会话 | 10 | 1.86 → 9.39 | 5490.1 / 5507.5 → 1068.0 / 1068.7 | 42.1 / 53.0 → 4.0 / 5.6 |
| 独立会话 | 20 | 1.84 → 9.52 | 10952.2 / 10953.3 → 2130.7 / 2131.8 | 43.3 / 51.4 → 3.9 / 6.8 |
| 同会话 | 1 | 1.76 → 8.15 | 593.5 / 593.5 → 122.7 / 122.7 | 40.1 / 41.5 → 3.4 / 3.4 |
| 同会话 | 5 | 1.88 → 9.40 | 2675.1 / 2675.1 → 560.0 / 560.0 | 40.7 / 42.4 → 5.3 / 6.8 |
| 同会话 | 10 | 1.96 → 9.02 | 5105.0 / 5106.2 → 1149.1 / 1149.3 | 38.7 / 42.9 → 5.9 / 7.0 |
| 同会话 | 20 | 1.87 → 9.45 | 11079.0 / 11079.5 → 2215.3 / 2217.0 | 42.9 / 65.2 → 6.1 / 8.6 |
| 重试回读 | 1 | 4.70 → 12.33 | 220.7 / 220.7 → 81.2 / 81.2 | 39.2 / 39.2 → 2.0 / 2.0 |
| 重试回读 | 5 | 4.74 → 12.03 | 1092.8 / 1092.8 → 425.1 / 425.1 | 41.5 / 46.4 → 2.7 / 3.1 |
| 重试回读 | 10 | 4.93 → 11.89 | 2026.5 / 2026.6 → 850.3 / 851.0 | 36.1 / 53.6 → 2.2 / 2.4 |
| 重试回读 | 20 | 4.35 → 11.81 | 4832.9 / 4834.5 → 1709.9 / 1710.1 | 51.5 / 62.6 → 2.4 / 2.9 |
| 混合写入 | 1 | 1.43 → 7.04 | 809.4 / 809.4 → 149.4 / 149.4 | 81.3 / 91.0 → 4.9 / 7.3 |
| 混合写入 | 5 | 1.64 → 9.30 | 3291.4 / 3291.4 → 556.6 / 556.6 | 66.1 / 80.5 → 6.2 / 6.8 |
| 混合写入 | 10 | 1.53 → 9.74 | 6752.4 / 6753.0 → 1039.8 / 1039.8 | 67.4 / 116.5 → 4.1 / 6.6 |
| 混合写入 | 20 | 1.57 → 9.63 | 12874.9 / 13053.6 → 2085.6 / 2085.9 | 67.7 / 91.3 → 6.2 / 6.8 |

20 并发时，每组 40 个样本。独立会话及同会话的 HTTP p95 明显改善，混合组也有相近趋势。PostgreSQL 在本轮池统计中排队、等待累积及错误均为零。20 并发写锁操作的 p95，SQLite 约 0.12～0.14 ms，PostgreSQL 约 0.57～0.68 ms。两边的锁操作分别为 SQLite 的 `BEGIN IMMEDIATE` 和 PostgreSQL 的 `SELECT … FOR UPDATE`。指标含各自语句耗时，吞吐差异不归因于单一锁操作。

本地保持 SQLite 为默认，PostgreSQL 作为会话与运行状态的可选后端。现场用工作站、应用服务器、正式数据规模和实际 PE / EE 请求再确定容量、运维条件和切换决定，入口为 GitHub Issue #6。本地试点保持原存储的 Tool 结果及其他数据库。会话请求的去重范围为同一会话及客户端消息编号。PostgreSQL 正在处理的重复请求返回可重试冲突，完成后返回已保存的同一轮结果。进程异常导致的未释放租约可过期，业务处理阶段不占用连接。

### 验证证据

- 同一 Windows 主机使用原生 PostgreSQL、独立数据库和本地夹具完成批量对照。完整矩阵原始 JSON 位于被忽略的 `runtime/quality/issue-5-windows-pilot/` 下的 `sqlite-final.json` 和 `postgres-final.json`。
- Windows 上的原生 Uvicorn 服务经环回 HTTP 启动，确认写入、幂等回读、审计和永久删除。原生 `pg_dump` 与 `pg_restore` 在新目标库恢复了该会话的两条消息及一个运行记录。记录为 `native-smoke-final.log`。
- WSL 完整离线门通过，发现 1644 项 Python，1537 个非系统用例中 5 个条件跳过，系统 107/107、覆盖率 88%、Node 85/85、Chromium 48/48。RAG、OCR、Playbook、Ready、Trace 及仓库边界检查通过。默认 SQLite 路径的验证记录为 `runtime/quality/issue-5-full.log`。
- Windows PostgreSQL 定向 6/6。覆盖一致快照导入、幂等重跑、冲突事务回滚后重跑、后续写入导回 SQLite，以及同步与流式之间的并发重试互斥。最终记录为 `native-tests-final.log`。当前主机使用隔离目录和独立依赖，内网目标主机的安装及容量留待现场验收。
