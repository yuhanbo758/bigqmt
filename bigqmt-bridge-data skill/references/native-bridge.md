# 从原生接口生成桥接代码

先确认要交付的层次。已有服务只取数时复用外部客户端。新增原生能力时同时写清内置模型、HTTP 请求和响应、外部调用、失败处理及隔离测试。附上使用的[原生专题](../docs/索引.md)和目标实现位置。避免把未经核对的接口名写进可执行代码。

## 两套协议的接口对应

| 需求 | 内置 Python | 国信 iQuant 1690 | 独立模板 1693 |
|---|---|---|---|
| 就绪和版本 | 已加载的模型、ContextInfo、回调状态 | GET /quote_health，核对 source、build、ready、paths | GET /health，核对 product、api_version、market_data、runtime_ready、rpc_ready |
| Tick 和五档 | ContextInfo.get_full_tick([code]) | /batch_ticks，data 按证券索引 | /tick 或 /market，data 是一只证券的原始快照 |
| 分钟线与日线 | ContextInfo.get_market_data_ex | /batch_minutes、/batch_daily、/quotes/history | /history_data，单只证券，time 来自索引 |
| 指定交易日补线 | 内置全局函数 download_history_data | v4 的 /quotes/backfill 专用 POST 和按请求号 GET，外部用 QuoteClient.backfill | 模板没有补线接口，只读查询不触发下载 |
| 订阅与时钟 | subscribe_quote 或 subscribe_whole_quote、unsubscribe_quote | 基准行情推送维护时钟，诊断见 clock | RPC 心跳表示处理能力，不证明行情有推进 |
| 资金、持仓与成交 | get_trade_detail_data、账户主推 | 纯行情脚本不访问交易路径 | 仅按需求读取[交易桥接说明](native-trading.md) |

**实现位置**  国信版使用已部署的兼容模型和 [guoxin_quotes.py](../scripts/guoxin_quotes.py)。1691 是可选网页层。生成器仅提供通用模板。

通用版从 [qmt_bridge_server.py](../assets/standard_bridge/qmt_bridge_server.py) 和 [bridge_client.py](../assets/standard_bridge/bridge_client.py) 起步。仅做通用行情导出时用 [qmt_bridge_client.py](../scripts/qmt_bridge_client.py)。不要把两版同名路由、健康字段、鉴权或数据形状互换。

## 调度和生命周期

按[系统函数](../docs/系统函数.md)核对目标版本。生成时保留已有 init、after_init、handlebar 和 stop，在现有入口接入，不在文件后面重复定义回调。

1. init(ContextInfo) 做配置、必要订阅与定时器注册。纯行情不注册交易账号。依赖交易日历的首次读取留到初始化结束后。不要在导入时启动监听、联网或写数据库。
2. 通用版用 ContextInfo.run_time("qmt_timer_callback", "1nSecond", start_time)，首次时间格式为 YYYY-MM-DD HH:MM:SS。回调是接收 ContextInfo 的模块级函数。按模板在 init 和 after_init 间防止重复注册。禁止用外部进程或常驻死循环维持模型调度。
3. 通用 HTTP 处理器校验请求后由 call_qmt 入队。qmt_timer_callback 或 handlebar 经 pump_context、drain_rpc、execute_rpc 进入 market。保持 require_qmt_thread 检查。划分排队过期和已执行但响应丢失两种情况。新路由同时维护服务端方法白名单、RPC 分派、能力声明、客户端校验、测试和 API 文档。
4. 国信 v4 的单次工作线程只处理已确认的历史补线编号。v3 在周六出现排队过期，v4 已在该客户端实测下载。不要把这个做法推广为所有券商原生函数均可跨线程调用，也不要把交易、账户查询或通用 RPC 挪入补线线程。
5. 保存订阅号和模型代次。停止时拒绝新任务、让过期任务失效，取消本模型持有的订阅，关闭自有监听并防止旧回调覆盖新状态。stop 只清理资源。

## 行情读取与输出

下面的函数在已获准调用原生行情的模型上下文内使用，不依赖 Flask、交易账号或外部行情包。它展示取数和分证券识别空结果，返回值中的 DataFrame 仅供模型内部后续处理。

```python
def read_native_day(context, codes, day, period="1m"):
    from datetime import datetime
    if isinstance(codes, str) or not codes or period not in ("1m", "5m", "1d"):
        raise ValueError("需要非空证券列表和明确周期")
    if len(day) != 8 or datetime.strptime(day, "%Y%m%d").strftime("%Y%m%d") != day:
        raise ValueError("交易日使用 YYYYMMDD")
    codes = list(dict.fromkeys(codes))
    fields = ["time", "open", "high", "low", "close", "volume", "amount"]
    frames = context.get_market_data_ex(
        fields=fields, stock_code=codes, period=period,
        start_time=day + "000000", end_time=day + "235959", count=-1,
        dividend_type="none", fill_data=False, subscribe=False,
    ) or {}
    missing = [code for code in codes if frames.get(code) is None or frames[code].empty]
    return {code: frames[code] for code in codes if code not in missing}, missing
```

调用前先按目标协议校验证券和批次上限。原生 count=-1 仅用于上例的明确日期范围，两个 HTTP 客户端各有正整数上限。区分整只无数据、窗口不完整、字段无效和原生调用异常。DataFrame 不能用布尔表达式判断真假。

- **行情时点**  最新快照用 context.get_full_tick(codes)，按证券取字典。原生时间字段与索引分别解析，先判断是否为完整日历时间或 Unix 时间，再转北京时间。保留原始值便于排查。仅有日期的日线不能推断精确成交时间。周末先核对指定的已结束交易日。
- **五档**  核对 lastPrice、lastClose、bidPrice、askPrice、bidVol、askVol，按原始序号配对买卖价量。空档、单边报价、无效数与整只缺失分开报告，不将缺档补零或把下一档前移。快照不能代替历史 Tick。
- **序列化**  逐证券、逐行生成普通字典，处理标量、数组、NaN、无穷和极值占位。用严格 JSON 验证。按[数据字典](../docs/数据字典.md)确认数量和金额单位，保留复权方式。前复权 K 线与原始快照不能直接比价。不要擅自改写现有接口的 time 口径。
- **订阅**  国信时钟用 context.subscribe_whole_quote([code], callback=callback)，停止时用 context.unsubscribe_quote(subscription_id)。先核实目标券商回调形状和返回值。首个 Tick 建基线，重复、回退或过期的时间不能续期。接收时间、回调心跳和行情时间分开记录。
- **扩展字段**  查合约属性、指数成分、财务数据或 ETF 净值时先在[行情函数](../docs/行情函数.md)找所属函数与数据字典。明确查询基准日、权限和单位，不能假定所有字段都能传给 get_market_data_ex。

## 外部调用示例

国信版将技能 scripts 目录放在导入路径中。默认走只读查询，只有明确获准补线时传入 repair=True。原生调用由 iQuant 负责，外部 Python 只与已核对的本地服务通信。

```python
from guoxin_quotes import QuoteClient

def guoxin_minutes(code, day, repair=False):
    client = QuoteClient()
    if repair:
        report = client.backfill(code, day, period="both", wait=30)
        if not report["verified"]:
            raise RuntimeError((report["state"], report.get("error"), report["after"]))
        return report["data"], report["after"]
    result = client.history(code, period="1m", count=300, dividend_type="none",
                            start_time=day + "090000", end_time=day + "150000")
    return {"1m": result["data"]}, result["minute_quality"]
```

只读分支交付的是原始记录与提示，不宣称完整。用户只要求只读脚本时去掉补线分支。补线需核对[按需补线规则](guoxin.md#按需补线)，使用内置 download_history_data(code, "1m", day, day) 后限时回读，返回 None 不代表数据已落地。仅在本国信实例按 1m 补入后复核 5m。移植到其他客户端要查明各基础周期能否独立下载。

通用版在生成目录内导入完整客户端。此函数只执行健康检查和只读查询。

```python
from bridge_client import BridgeClient

def standard_minutes(code, day):
    client = BridgeClient()
    client.health(["market_data"])
    return client.history_data(
        code, period="1m", count=300, fields=["open", "high", "low", "close", "volume"],
        start_time=day + "090000", end_time=day + "150000",
        dividend_type="none", fill_data=False, subscribe=False,
    )
```

## 部署与隔离验证

国信模拟编辑器的 Python 3.12.10 曾在 GBK 副本上通过中文与隔离 SQLite 验证。独立解释器通过不能证明编辑器解码、实盘回调或其他券商权限。工作稿用 UTF-8。仅授权部署时对副本改写首行声明，严格转成无 BOM GBK，回读逐字比较并用目标解释器编译实际字节。普通文件写入受限时，先确认实际能力，避免给只读取数引入必需的本地状态文件。

生成后按[开发与交付](building.md)执行离线回归。至少用假 ContextInfo 验证缺证券、空表、乱序和跨日，假 HTTP 验证错误服务、字段不匹配、超时和重复请求。分钟样例覆盖 09:30 单列、14:58 或 14:59 缺省、14:59 错误截止、五分钟价量错位。只在已获授权的目标终端核对加载和回读。分别报告源码、生成副本、磁盘部署、运行版本和实际数据。
