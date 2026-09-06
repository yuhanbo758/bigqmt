# AGENTS.md

本文件说明 `bigqmt` 的当前发布边界、目录职责和协作约束。重要变更后应同步更新；当前用户需求和当前实测结果优先于历史记录。

## Agent 规则

Use $skill-auto-update on every turn to distill durable feedback into the narrowest existing skill.

公开 GitHub 仓库发布或更新其 README 时，必须在 `README.md` 末尾保留完整的标准营销区块：作者信息、相关链接、联系方式、两张公开二维码图片、致谢与 Star 提示。只要作者信息不完整，就补全该区块；私有仓库或非 GitHub 远端不自动添加，除非用户明确要求。

处理大QMT服务端、`ContextInfo` 生命周期、原生行情、账户、订单或回调时，使用 `bigqmt-helper` 核对大QMT内置模型约束。修改或生成本项目的完整桥接时，使用 `bigqmt-bridge-data`，并以 `qmt_bridge_standard/` 为唯一实现基线。

## 项目概述

**项目名称：** `bigqmt`

**当前产品：** `qmt_bridge_standard`，`api_version=1`。这是独立的大QMT HTTP 桥接标准包：大QMT内置 Python 提供单文件服务端，外部 Python 通过标准库客户端查询行情、账户、订单状态、账本与事件。

**已移除的历史实现：** `大QMT外部调用web服务/`。它不是当前部署入口、回归基线或新功能的合并来源。

**当前验证阶段：** 已具备隔离测试、Python 3.6/GBK静态校验与有限的实际运行检查。真实柜台接受、成交回调及账本落地尚未验收，不能用 HTTP 200、预演、空事件流或静态测试替代。

## 目录结构

```text
bigqmt/
├── README.md
├── AGENTS.md
├── qmt_bridge_standard/                 # 唯一可部署的桥接实现
│   ├── qmt_bridge_server.py             # 大QMT内置环境服务端
│   ├── bridge_client.py                 # 外部标准库客户端
│   ├── example_data.py                  # 只读数据示例
│   ├── example_order.py                 # 默认 dry-run 的订单示例
│   ├── example_events.py                # 事件消费示例
│   ├── check_runtime.py                 # 已加载服务的实际诊断
│   ├── test_server.py / test_client.py  # 隔离测试
│   ├── validate_source.py               # 静态编译、Python 3.6、GBK检查
│   ├── API.md / DEPLOYMENT.md
│   ├── TRADING_AND_EVENTS.md / TESTING.md
│   └── runtime_*.json、WEEKEND_*.md     # 脱敏验证证据
└── bigqmt-bridge-data skill/            # 可复用 Skill、生成器与模板副本
```

`bigqmt-bridge-data skill/assets/standard_bridge/` 是标准包的模板副本。修改标准包可复用内容时，必须同步核对对应模板、更新 `assets/template_manifest.json` 哈希，并运行 Skill 自身测试；不得将用户配置、数据库、日志或策略写回模板。

## 技术与运行约束

| 范围 | 约束 |
| --- | --- |
| 服务端环境 | 仅大QMT内置 Python 3.6 与 `ContextInfo`；不引入 `xtquant`、`xtdata`、`xttrader` 或外部常驻调度器。 |
| 外部环境 | `bridge_client.py` 与示例仅依赖 Python 标准库；外部解释器不能替代大QMT加载服务端。 |
| 编码 | 工作区 UTF-8；服务端首行保留 GBK 声明。实际部署前用 `validate_source.py --deploy-output` 显式生成并校验 GBK 副本，绝不覆盖已存在的部署文件。 |
| 监听范围 | 固定 `127.0.0.1:1693`，不自动切换端口，不提供公网/局域网监听。 |
| 原生调用 | HTTP 线程仅入队；`init` 注册 `run_time`，定时回调/`handlebar` 在 `ContextInfo` 作用域内执行 RPC。`/health` 的 `rpc_ready` 是实际调用前置条件。 |
| 持久化 | 仅使用部署者明确选择的独立 SQLite 账本；初始化必须拒绝其他应用数据库，不迁移旧系统记录。 |

服务端生命周期为 `init(ContextInfo)` → `after_init(ContextInfo)` → 定时回调/`handlebar(ContextInfo)` → `stop(ContextInfo)`。`init` 注册每秒定时器并设置已启用账户；`after_init` 启动 HTTP 服务；`stop` 只关闭资源、唤醒等待者并清空旧 RPC，不得报单或撤单。

## API 与订单边界

- 健康接口必须返回 `product=qmt_bridge_standard`、`api_version=1`。客户端对每项业务请求先验证所需 capability，不能只因端口可通就向未知服务发送请求。
- 历史数据默认 `fill_data=false`、`subscribe=false`，不自动下载或补齐本地缓存。缺失或陈旧数据须如实报告。
- 账户类型只使用 `normal`、`credit` 别名；普通与信用账户独立启用。信用订单必须显式传入已核对的 `op_type`，不猜测融资、还款、最小单位或资金拆分。
- `POST /trade/order` 采用直接订单路径，禁止同时写旧中转表。`user_order_id` 是调用方持久化的稳定请求号；相同请求号参数冲突必须拒绝。
- `dry_run=true` 是默认值。真实订单必须同时通过服务端账户配置、独立账本、`BRIDGE_ALLOW_LIVE_ORDERS`、客户端 `confirm_live_order=LIVE_ORDER` 和执行时段校验。新代码不得默认打开真实订单。
- POST 超时、连接中断或提交状态未知时，先用原 `user_order_id` 查询委托、成交和账本；禁止换号或自动重报。
- `passorder` 提交结果、柜台委托状态、成交回调和 SQLite 账本是不同事实层级。只有逐笔成交回调与成功落账才能证明成交记录；HTTP、心跳、空事件流、预演和静态测试都不能证明成交。
- 事件消费者必须保存 `stream_id`、游标和缺口状态；发生 `history_truncated` 或 `bridge_gap` 时，以委托、成交与账本对账，不能把查询恢复伪装为原始回调。

## 配置与隐私

`qmt_bridge_server.py` 顶部保留可审阅的占位配置：`ENABLE_NORMAL_ACCOUNT`、`ENABLE_CREDIT_ACCOUNT`、`NORMAL_ACCOUNT_ID`、`CREDIT_ACCOUNT_ID`、`DB_PATH`、`BRIDGE_HOST`、`BRIDGE_PORT`、`BRIDGE_ACCESS_TOKEN`、`BRIDGE_ALLOW_LIVE_ORDERS`。

- 账号、令牌、数据库路径、日志、授权标记、私人策略、个人持仓及成交记录不得提交到仓库或 Skill。
- 令牌不得出现在 URL、命令行、日志或异常文本中；客户端禁止 HTTP 重定向和 POST 自动重试。
- 发布前扫描源码、Markdown、JSON 和生成包，确认没有敏感配置或机器私有路径；报告只记录相对路径、哈希、计数和必要状态。
- 不修改其他桥接项目、旧业务库或统一报单监控器；本标准包不替代其条件单、融资拆分或跨策略对冲功能。

## 验证流程

先在项目根目录执行离线验证：

```powershell
python -B -m unittest discover -s .\qmt_bridge_standard -p 'test_*.py' -v
python -B .\qmt_bridge_standard\validate_source.py
python -B -m unittest discover -s '.\bigqmt-bridge-data skill\tests' -p 'test_*.py' -v
```

修改服务端原生接口、生命周期、订单、回调或生成模板后，按以下顺序处理：

1. 用 `bigqmt-helper` 的本地文档核对接口签名与大QMT内置模型语义。
2. 更新 `qmt_bridge_standard/` 的实现、示例、API、部署和测试说明；必要时同步模板与清单哈希。
3. 执行隔离测试、静态 Python 3.6/GBK 校验、`git diff --check` 和敏感信息扫描。
4. 仅在用户已授权并已加载实际大QMT模型后，运行 `check_runtime.py`。核对 `/health` 的版本、能力、`runtime_ready`、`rpc_ready`、定时器和源码哈希；磁盘文件更新不代表进程已重载。
5. 报告必须明确区分静态通过、隔离通过、大QMT已加载、行情/账户查询通过、订单预演、柜台接受、成交回调和账本落地。

`TESTING.md` 记录的 75 项测试是隔离结果；现有运行报告中已验证的 Tick、日线、账户查询和订单预演也不能扩大为真实成交验收。分钟缓存不完整时应保持失败关闭或观察，不擅自下载补数。

## 变更日志

| 日期 | 变更内容 | 影响范围 |
| --- | --- | --- |
| 2026-09-06 | 切换为 `qmt_bridge_standard` 唯一基线，移除旧桥接目录，并同步根 README 与协作约束 | 全仓库 |
| 2026-06-02 | 初始化项目 AI 上下文，记录早期桥接结构 | 历史记录 |
