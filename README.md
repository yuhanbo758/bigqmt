# bigqmt：通用大QMT HTTP 桥接

`bigqmt` 提供独立、可审计的大QMT HTTP 桥接基线。它将运行在大QMT内置 Python 中的 `ContextInfo` 能力，通过本机 HTTP 接口提供行情、账户查询、受严格门禁保护的直接订单、成交账本和事件订阅能力。

当前发布的唯一实现基线为 [`qmt_bridge_standard/`](qmt_bridge_standard/)。早期的 `大QMT外部调用web服务/` 实现已移除，不再作为部署或二次开发入口。

## 设计边界

- 协议标识为 `qmt_bridge_standard`，`api_version=1`；默认仅监听 `http://127.0.0.1:1693`，不会自动切换端口或开放公网。
- 服务端必须由大QMT策略生命周期加载；外部 Python 只能使用客户端调用，不能用外部解释器直接启动服务端代替大QMT。
- 原生 `ContextInfo` 调用由定时回调线程内的 RPC 队列执行。HTTP 可连接不等于大QMT回调已就绪，使用前须检查 `/health` 中的 `runtime_ready`、`rpc_ready` 与定时器状态。
- 普通账户、信用账户、SQLite 账本和真实下单均默认关闭、未配置。纯行情使用无需配置账户。
- 订单示例默认 `dry_run=true`。真实报单还必须同时满足服务端开关、账户配置、独立账本、交易时段校验以及客户端 `LIVE_ORDER` 双确认；这仍只代表提交阶段，不能视为柜台接受或成交。
- 订单采用直接下单路径，不写旧项目的中转委托表。超时或状态未知时保留同一 `user_order_id` 查询对账，禁止换号盲目重报。

## 仓库结构

```text
bigqmt/
├── README.md
├── AGENTS.md
├── qmt_bridge_standard/                 # 当前唯一桥接实现与可部署基线
│   ├── qmt_bridge_server.py             # 大QMT单文件服务端
│   ├── bridge_client.py                 # 外部标准库客户端
│   ├── example_data.py                  # 只读行情示例
│   ├── example_order.py                 # 默认 dry-run 的订单示例
│   ├── example_events.py                # 长轮询与 SSE 示例
│   ├── check_runtime.py                 # 已加载服务的只读/预演诊断
│   ├── test_server.py / test_client.py  # 隔离测试
│   ├── validate_source.py               # Python 3.6、GBK 与哈希校验
│   ├── API.md                           # HTTP 接口合同
│   ├── DEPLOYMENT.md                    # 配置与部署流程
│   ├── TRADING_AND_EVENTS.md            # 下单、回推与账本语义
│   └── TESTING.md                       # 分层验证与限制
└── bigqmt-bridge-data skill/            # 可复用 Skill 与标准模板副本
```

## 快速开始

### 1. 配置并静态检查服务端

在 [`qmt_bridge_standard/qmt_bridge_server.py`](qmt_bridge_standard/qmt_bridge_server.py) 顶部按注释填写仅本次需要的配置。默认值已经是安全的只读状态：本机监听、账户关闭、账本路径为空、真实下单关闭。

服务端源文件以 UTF-8 维护，并保留首行 GBK 声明；部署到大QMT前必须显式生成 GBK 副本，不能直接把 UTF-8 源文件当作部署文件。

```powershell
Set-Location .\qmt_bridge_standard
python -B .\validate_source.py

# 仅在确实准备加载大QMT时生成；目标文件必须不存在。
python -B .\validate_source.py --deploy-output .\deployment\qmt_bridge_server.py
```

将生成的 GBK 副本加载为大QMT模型后，确认日志出现定时器注册及首次回调，再检查健康接口：

```powershell
Invoke-RestMethod http://127.0.0.1:1693/health
```

健康响应的 `product` 应为 `qmt_bridge_standard`、`api_version` 应为 `1`；只有 `runtime_ready=true` 且需要原生调用时 `rpc_ready=true`，才可继续使用行情、账户或订单接口。

### 2. 从外部 Python 调用

`bridge_client.py` 只依赖 Python 标准库，默认 75 秒超时并禁止 POST 自动重试：

```python
from bridge_client import BridgeClient

client = BridgeClient()
health = client.health(["market_data"])
tick = client.tick("600000.SH")
daily = client.history_data("600000.SH", period="1d", count=10)
print(health["source_version"], tick["data"], daily["data"])
```

也可运行仓库内的示例：

```powershell
Set-Location .\qmt_bridge_standard
python -B .\example_data.py
python -B .\example_order.py --stock-code <证券代码> --account-type normal --action BUY --price <价格> --volume <数量> --user-order-id <稳定请求号>
python -B .\example_events.py
```

上述订单命令仍为参数预演；尖括号表示需要自行替换的占位值，不能原样执行。

## HTTP 接口概览

所有业务响应使用 JSON 信封并带 `status`。客户端会先验证健康接口的产品、版本和所需能力。

| 接口 | 用途 |
| --- | --- |
| `GET /health` | 读取产品、版本、能力、运行状态、定时器与端口。 |
| `GET /tick`、`GET /market`、`GET /history_data` | 查询最新行情和历史数据；历史默认 `fill_data=false`、`subscribe=false`，不会自动补下载。 |
| `GET /assets`、`GET /positions`、`GET /orders`、`GET /trades` | 查询已启用的普通/信用账户数据。 |
| `POST /trade/order` | 订单预演或受多重门禁保护的直接下单。 |
| `GET /trade/ledger` | 查询本桥接独立 SQLite 账本中的已落账成交。 |
| `GET /events`、`GET /events/stream` | 长轮询与 SSE 事件消费；事件流不等同于完整成交记录。 |

完整参数、错误语义和事件游标处理见 [API.md](qmt_bridge_standard/API.md) 与 [交易与回推说明](qmt_bridge_standard/TRADING_AND_EVENTS.md)。

## 配置与安全

服务端配置均在 `qmt_bridge_server.py` 顶部，主要包括：

| 配置 | 默认值 | 说明 |
| --- | --- | --- |
| `BRIDGE_HOST` / `BRIDGE_PORT` | `127.0.0.1` / `1693` | 本版仅允许本机监听，端口冲突须处理后重载，不使用备用端口。 |
| `BRIDGE_ACCESS_TOKEN` | 空 | 可选 HTTP 令牌；服务端与客户端必须一致，禁止写入 URL、命令行或日志。 |
| `ENABLE_NORMAL_ACCOUNT` / `ENABLE_CREDIT_ACCOUNT` | `False` | 独立启用普通或信用账户；账号默认为空。 |
| `DB_PATH` | 空 | 用户明确选择的独立 SQLite 账本路径；空路径表示未启用账本。 |
| `BRIDGE_ALLOW_LIVE_ORDERS` | `False` | 服务端真实报单开关，不能被客户端确认绕过。 |

不要提交账号、令牌、数据库、日志、授权标记、个人策略或业务成交记录。信用账户订单必须显式提供经原生接口核对的 `op_type`；本项目不猜测融资、还款或拆单枚举。

## 验证状态

标准包附带的 2026-09-05 隔离记录显示：Python 3.12.4 与大QMT Python 3.6.8 的独立副本均通过 75 项测试；9 个 Python 文件的 Python 3.6 兼容性、GBK 往返与字节编译检查通过。复现命令：

```powershell
python -B -m unittest discover -s .\qmt_bridge_standard -p 'test_*.py' -v
python -B .\qmt_bridge_standard\validate_source.py
```

这属于假 `ContextInfo`、拦截 `passorder`、临时 SQLite 与本机临时端口的隔离验证。实际运行记录已证明新版可在大QMT中启动定时器、恢复 RPC、读取部分 Tick/日线并完成账户查询与订单预演；分钟缓存覆盖仍可能不足，真实柜台接受、成交回调及账本落地均未验收。请以 [TESTING.md](qmt_bridge_standard/TESTING.md) 和 [周末运行报告](qmt_bridge_standard/WEEKEND_RUNTIME_CHECK_20260905.md) 中的分层结论为准。

## 文档与协作

- [部署说明](qmt_bridge_standard/DEPLOYMENT.md)
- [API v1](qmt_bridge_standard/API.md)
- [交易、账本与事件回推](qmt_bridge_standard/TRADING_AND_EVENTS.md)
- [验证说明](qmt_bridge_standard/TESTING.md)
- [AI 协作约束](AGENTS.md)

## 👨‍💻 作者信息

**余汉波** - 编程爱好者-量化交易和效率工具开发

- **GitHub**: [@yuhanbo758](https://github.com/yuhanbo758)

- **Email**: yuhanbo@sanrenjz.com

- **Website**: [三人聚智](https://www.sanrenjz.com)

## 🌐 相关链接

- 🏠 [项目主页](https://www.sanrenjz.com)

- 📚 [在线文档](https://docs.sanrenjz.com)（财经、代码和库文档等）

- 🛒 [插件商店](https://shop.sanrenjz.com)（个人开发的所有程序，包括开源和不开源）


## 联系我们

[联系我们 - 三人聚智-余汉波](https://www.sanrenjz.com/contact_us/)

python 程序管理工具下载：[sanrenjz - 三人聚智-余汉波](https://www.sanrenjz.com/sanrenjz/)

效率工具程序管理下载：[sanrenjz-tools - 三人聚智-余汉波](https://www.sanrenjz.com/sanrenjz-tools/)

智能codebot下载：[sanrenjz-codebot - 三人聚智-余汉波](https://www.sanrenjz.com/sanrenjz-codebot/)

![三码合一](https://gdsx.sanrenjz.com/image/sanrenjz_yuhanbolh_yuhanbo758.png?imageSlim&t=1ab9b82c-e220-8022-beff-e265a194292a)

![余汉波打赏码](https://gdsx.sanrenjz.com/image/%E6%89%93%E8%B5%8F%E7%A0%81%E5%90%88%E4%B8%80.png?imageSlim)

## 🙏 致谢

感谢所有为本项目贡献代码和想法的开发者们！

---
**⭐ 如果这个项目对您有帮助，请给它一个 Star！**
