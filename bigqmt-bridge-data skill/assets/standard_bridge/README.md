# 独立通用大QMT桥接

本目录由Skill模板生成，可独立复制使用，不依赖Skill目录或父项目。默认本机1693、产品qmt_bridge_standard、API v1。没有网页或项目外执行器。

| 文件 | 用途 |
| --- | --- |
| qmt_bridge_server.py | 大QMT单文件服务端；配置在顶部，账号和DB_PATH默认空，账户及真实报单默认关闭 |
| bridge_client.py | 标准库完整客户端：行情/账户/下单/账本/长轮询/SSE |
| example_data.py | Tick与历史示例 |
| example_order.py | 默认dry-run报单示例，真实模式需双确认 |
| example_events.py | 独立事件监听，不触发订单 |
| check_runtime.py | 显式实际服务检查；区分预演、连接与尚未验证的成交 |
| test_server.py / test_client.py | 假ContextInfo、拦截passorder、临时库的隔离测试 |
| validate_source.py | 静态编译、Python 3.12 原生编译、3.6 语法与 GBK 往返、显式部署转换 |
| API.md / TRADING_AND_EVENTS.md | 完整接口、稳定请求号、回调和账本合同 |
| DEPLOYMENT.md / TESTING.md | 部署配置及分层验证 |
| GENERATED_MANIFEST.json | 生成时文件SHA256；用户后续修改后需重新验证 |

先阅读DEPLOYMENT.md并配置部署副本。工作区UTF-8，首行声明为 UTF-8。部署时由 validate_source.py 对副本改写声明并真正转码。服务器只能在大QMT中运行；外部客户端/示例只使用标准库。

在本目录离线自检，不连接QMT：

```powershell
python -B -m unittest discover -s . -p 'test_*.py' -v
python -B .\validate_source.py
```

获准访问运行服务后才运行example_data.py、example_order.py、example_events.py或check_runtime.py。生成和静态验证不代表柜台通过；报价示例及隔离记录不作为真实交易依据。
