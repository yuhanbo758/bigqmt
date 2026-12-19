---
name: bigqmt-bridge-data
version: 1.1.0
description: 读取和导出大 QMT 行情，按需补下载沪深股票分钟线，开发、修改、审查或排查大 QMT HTTP 桥接。按内置 Python 文档生成 ContextInfo 模型、Tick 与五档、K 线、订阅和委托成交回调代码。支持国信 iQuant 1690、三人聚智「大QMT桥接网页」、独立桥接模板 1693 和 Python 3.12 外部客户端。不用于 MiniQMT 或 xtquant。
metadata:
  runtime: Python 3.12，工具只用标准库，通用模板保留 Python 3.6 语法兼容检查
---

# 大 QMT 行情与桥接开发

先区分目标。已有项目以实际源码、部署映射和当前进程能力为准。只取行情时使用 GET 客户端，不生成交易代码，不启动或重载模型，不通过交易请求验证连接。

| 任务 | 入口 |
| --- | --- |
| 国信 iQuant、三人聚智「大QMT桥接网页」或 1690 接口排查 | [国信行情](references/guoxin.md) 和 scripts/guoxin_quotes.py。1691 只供网页使用 |
| 现有通用版 qmt_bridge_standard、1693 取数或 CSV | scripts/qmt_bridge_client.py 和[行情使用](references/market-data.md)、[接口](references/api.md)。核对产品、API v1、market_data、上下文和 RPC 心跳 |
| 新建独立项目、定制服务端、生成完整客户端 | [开发与交付](references/building.md)、[模板 API](assets/standard_bridge/API.md) 和 scripts/generate_bridge.py |
| 报单、回调、SSE、长轮询与账本 | 先判定中转或直接报单，再看[交易与事件](assets/standard_bridge/TRADING_AND_EVENTS.md)及目标执行器。通用模板用 bridge_client.py |
| 连接异常、超时、回调停滞或重载问题 | [排障和验证](references/diagnostics.md) |

## 生成桥接代码前

本技能已收录 bigqmt-helper 的大 QMT 原生专题摘要、官方正文入口和桥接示例。默认按 Python 3.12 开发，可独立查阅。仅调用已有 HTTP 服务时按上表使用对应客户端。

1. 编写或修改内置模型时先查[原生文档索引](docs/索引.md)，按需求只读相关专题。对照[接口映射与 Python 示例](references/native-bridge.md)确定原生函数归属、调用线程、生命周期、HTTP 路由和客户端方法。涉及账户、信用额度或成交主推时另读[交易字段与回调](references/native-trading.md)。
2. 按目标版本核对签名、字段单位、时间与复权、权限、空结果和错误处理。遇到缺项或版本差异，查专题内的迅投正文和目标券商实现，标明待验证项。仅用户要求旧版时另查旧版文档。
3. 分开交付模型内代码与外部调用，列明运行位置、请求与返回样例、失败语义和隔离测试。已有项目复用现有入口。新增 HTTP 能力时同步核对服务端、客户端、能力声明和测试。

## 国信分钟线核验

国信 1m、5m 查询先读 [分钟线核验](references/guoxin.md#分钟线核验)。检查 minute_quality、目标交易日和实际时间范围。不能凭 240 根、48 根或 HTTP 成功断定数据可靠。周末按目标已结束交易日核对，不因时钟等待推进触发补线或重载。

用户明确要求补历史分钟线时，按[按需补线](references/guoxin.md#按需补线)核对本机模型能力和已授权范围。使用 backfill 逐只、逐日先查后补，只对缺口发起原生请求，回读验证后再提供数据。未确认成功先只读复查，不能凭 submitted、None 或下载进度认定恢复。

不同协议不能靠更改端口互换。不要扫描端口、自动回退或向其他服务发送令牌。如果只要求为已有服务编写脚本，交付最小客户端和离线测试。核对证券、时区、周期、复权、数据时间、缺失和实际填充行为。缓存、接收时间、HTTP 成功均不能证明实时性。

## 独立生成与验证

以下命令在技能目录使用 Python 3.12 执行，输出到技能外的新目录。生成器只复制清单中的模板，拒绝覆盖非空目录，不含国信项目交易配置、网页、中转单或私人策略。

~~~powershell
$target = Join-Path $env:TEMP ("qmt-demo-" + [guid]::NewGuid())
python -B -X utf8 .\scripts\generate_bridge.py --output $target
python -B -X utf8 -m unittest discover -s $target -p 'test_*.py'
python -B -X utf8 (Join-Path $target 'validate_source.py')
~~~

核对 validation_py312.json 中 python_version、native_python312、passed 和服务端 gbk_roundtrip。源码和首行声明统一 UTF-8。仅显式部署时使用 validate_source.py 的 --deploy-output 为新副本改写声明、转无 BOM 的 GBK 并编译实际字节。3.6 语法检查是额外兼容检查。更新原生专题时遵循[文档适用范围](docs/索引.md#文档适用范围)。

- 新项目默认账号、数据库和令牌留空，账户及实盘开关关闭。模板通过 QMT 回调线程执行 RPC。只读导出脚本不提供交易入口。
- 同一委托仅选一个执行方。中转写表与直接 passorder 不能并用。提交前固化请求号，超时或返回 None、0 要先对账，不换号重报。区分预演、提交、柜台确认、原始成交和账本入账。按账户、交易日及成交身份幂等，部分成交与剩余量同事务提交，归属有歧义保留待核记录。
- 修改已有项目按真实执行路径最小改动。使用假 ContextInfo、拦截报单和连接层限定临时库。开发、部署、加载及真实交易各自需要对应授权与证据。
- 模板位于 assets/standard_bridge，改动后更新 assets/template_manifest.json 再验证生成副本。技能自测用 python -B -X utf8 -m unittest discover -s tests -p 'test_*.py'。维护国信取数脚本时比对项目与技能副本哈希。不要将账号、密钥、私有路径或业务记录复制进交付内容。

文档：https://docs.sanrenjz.com
