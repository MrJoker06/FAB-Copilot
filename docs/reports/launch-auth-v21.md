# FAB Insight 身份认证与启动入口 V2.1 · 本地验收

2026-12-16，开发分支 `feat/launch-modes`，起点 `e8b7ef72f5db6ac2efce0773feebe71372f01330`。在暂停工作树的 19 项修改上继续，保留原来用户改动。本文只记录开发候选。未提交、未推送、未更新 main、未接入公司域或部署内网。B002 保持不变。

## 如何复验

1. 使用 Python 3.11 和原有基础依赖。在 LDAPS 主机执行 `python -m pip install --no-index --find-links <wheel目录> -r requirements-ldap.txt`，再执行 `python -m pip check`。Windows 3.11.5 离线验证通过。新增可选客户端 ldap3 2.9.1（432192 字节）及其依赖 pyasn1 0.6.5（84807 字节），均为通用 wheel。WSL 使用隔离 Python 3.11.15。原基础、完整、OCR 依赖和 Node 版本不变。
2. 仅在开发机准备 JDK、OpenSSL 和 `runtime/quality/ldap-tools/unboundid-ldapsdk-7.0.3.jar`。将 JAVA_HOME 指向 JDK。运行 `python -m scripts.ldap_test --port 8897`，打开 `http://127.0.0.1:8897/login`。从终端提示的临时 accounts.json 读取对应账号本次随机密码。结束按 Ctrl+C。禁止使用真实账号。证书由测试 CA 签发，信任仅在该进程的客户端生效。
3. 可选浏览器复核以终端所示 directory 目录的父目录为临时根，执行 `node tests/e2e/support/ldap_login.cjs <临时根> 8897 roles`。每次从新目录开始。仅针对本地合成人员，角色场景会在临时实例内任命一名部门管理员。
4. 启动器可用 FAB_PYTHON 指定解释器。正式入口使用 `run.bat` 或 `bash run.sh`，首次配置见 [手动更新手册](../manual-update-guide.md) 和 [.env.example](../../.env.example)。未提交的源码在**隔离开发实例**用 `--source-mode worktree`。快照认证代码与当前入口不一致时拒绝启动。缺省和 off 都不能启动完整服务。非回环 Web 入口另需 HTTPS 证书和私钥绝对路径。只需预览时使用 `quick_start.bat --keep-data` 或 `bash quick_start.sh --keep-data`。
5. 仅授权运维在独立目录交互式初始化应急账号，执行 `python run.py --recovery-init`。故障时单独执行 `python run.py --recovery`，从本机打开终端的一次性链接，再输入应急密码。目录及权限保护由部署者负责。此轮没有初始化现场账号。

## 结果与边界

| 范围 | 本地验证结果 |
| --- | --- |
| P1 独立 LDAPS | 单独的 Java 进程只在回环随机端口提供 LDAPS，装入临时 LDIF。正式 Python 客户端校验证书，先用只读账号查登录名，再以该条目的 DN 绑定，反查唯一工号。Windows 和 WSL 通过浏览器登录 ph.pe → 000042、ph.ee → 000043、et.pe → 000044。姓名、部门、岗位、开班、本人明细正确，跨部门和跨岗位拒绝。另一人的密码返回 401。错误 CA 和目录断开阻止启动且未写实例 DB，Windows 运行中断开目录后新登录返回 503。未回退到演示或匿名。 |
| P2 正常入口与会话 | 登录页手动输入，服务端会话最长 8 小时。5 分钟人员复核间隔不改变到期时间。无闲置退出。退出撤销旧会话，同源工作台和后台标签页回到登录页。换人后无旧草稿和图片，读取前一人的附件返回 404。附件沿用原存储清理周期。 |
| P3 范围和角色 | 目录仅确定身份和人员属性。测试目录用 title 提供 PE/EE，未分配和来源错误分别处理。通过合成 mfg.super 在 FAB 中授予 wet.admin WET 范围后，后者可以管理 WET 支援，ET、模型管理和自提权均返回 403。普通工程师管理请求被拒。未调整既有默认授权范围。日常后台由员工会话和 FAB 授权控制。旧令牌输入界面仍留在前端的非员工测试分支，只有隔离测试夹具可模拟旧令牌校验，运行后端不接受此令牌。 |
| P4 快速体验 | 从无 scripts 的独立副本运行系统脚本。以一次性入口自动创建演示会话，小满（MOCK014、MFG、超级管理员）进入 PH 留言板，发留言、查人员、显示 PE/EE 开班。测试用了 --no-browser 读取临时入口并通过 Chromium 打开。重复使用被拒。--keep-data 同端口重启保留留言，旧会话无效。使用无害占位配置验证隔离。预览不接正式模型、公司 RAG 或外部视觉服务。 |
| P5 应急恢复 | 用独立目录及合成凭据验证。只复制 run.py、fab_recovery.py，以 python -S 冷启动，不可达 LDAP 和不可用 DB 不影响应急登录。未初始化、错误密码、过期、代理头与业务请求被拒。5 次失败锁定 15 分钟，应急会话最长 15 分钟。可看本机运行信息和应急审计、轮换自身口令、退出。LDAP 和业务库状态均标为未探测。不能重置正式超管、任免、查业务数据或执行 SQL。 |
| P6 发布准备 | 从 B002 直接比较到本地交付树，34 条本批交付路径，累计 246 条。使用临时 Git 索引复验正向和反向应用。测试服务、JAR、账号、证书、测试和数据库不进入交付差异。安装和回退步骤见手册。 |

## 定向检查

- 开启本机测试目录环境开关 FAB_TEST_LDAPS=1，在已隔离的测试配置下运行 `python -m unittest tests.test_quick_launch tests.test_fab_recovery tests.test_startup_script tests.test_api_runtime_boundaries tests.test_ldaps_protocol`。Windows 50 通过、2 跳过（无符号链接创建权限），WSL 52 通过。早期扩大范围的 112 项回归 Windows 110 通过、同 2 项跳过，WSL 112 通过。批次重叠，不相加。
- 再扩大至 131 项时，两端均有 4 项 tests.test_browser_test_server 因独立工作树缺少参考库报错。隔离重建 7 天合成库并补齐模拟模型登记与模拟目录后，单跑该模块 13 项和 6 项系统契约，两端均 19 通过。覆盖 Qwen 登记保留、监控、运行概览、同步和流式 Skill 与 Lot。没有读取原业务库，也没有用现有模型密钥验证。
- Chromium 执行 `tests/e2e/employee-login.spec.js` 中 Qwen、P4 支援、P3 撤权及到期、管理员缩权、超管任免、移动登录和双标签页退出，Windows、WSL 各 8 项通过。原基线串行运行 P4 和 P3 时，P4 的可见范围改变会使 P3 多出一个可选技能，P3 单独运行正常。改为每个用例单独建库，显式重启仍复用本用例状态，保留了原断言。另用 `node tests/e2e/support/quick_preview.cjs` 验证两端启动及同端口重启。
- `python scripts/check_repository.py`、`python scripts/check_module_boundaries.py`、`python scripts/check_modularization_boundaries.py` 和 `git diff --check` 通过。受管 344 个文件、0 个边界错误。Windows 和 WSL 分别运行 `python scripts/build_module_release.py --build-id launch-2.1 --output <独立目录>`，各构建 5 个模块包。WSL 运行 `python scripts/build_portable_unit.py --verify --output-dir <独立目录>` 复验 7 个独立单元。模块包构建不代表内网已安装。
- 仅针对 run 系列入口验收强制认证。直接启动裸 ASGI 的旧 off 模式仍用于隔离测试，不应作为正式入口。尚未验证现场 AD 登录名格式、禁用账号策略、真实工号/部门/岗位字段、组映射、站点 TLS 与部署机连通性。目录测试只验证协议。未执行真实公司数据、Oracle、模型或 Live 测试。应急初始化在 Windows 终端及 WSL 伪终端用一次性合成口令验证，冷启动登录已验证。未运行稳定版完整质量门。
