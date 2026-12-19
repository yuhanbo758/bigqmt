# 国信 iQuant 行情

国信 1690 接口依赖已运行且协议匹配的 iQuant 模型。包内仅提供该协议的外部客户端，不含私有模型或交易配置。普通行情查询只使用 GET。仅在用户明确要求补下载时使用 backfill。不要探测其他券商客户端。

## 三人聚智网页和模型的核验顺序

三人聚智「大QMT桥接网页」是可选网页层，使用 1691，独立于 1690 行情服务。包内不附带插件。

1. 1691 的就绪条件是本次网页子进程持有监听。关闭插件仅释放本次子进程。检查插件源码和已安装副本时，分别核实 settings.json 版本、入口文件哈希与三人聚智选择的解释器。
2. 1.1.0 起点击「检查行情接口」直读 1690 的 /quote_health。北京时间 15:30 前网页就绪时检查一次，之后仅手动检查。检查不能发起账户查询、报单或自动重载。保留原网页能独立打开的行为。模型的 python 字段来自 iQuant 内置解释器，和插件解释器分开看。
3. 核对 build 与本次部署源码的 BRIDGE_BUILD、/health 的 repair_version 一致。CLI 可以在 health 后加 --expect-build 和目标版本。退出码 2 也可能表示版本或接口清单不符。404 时先核对实际加载的 iQuant 模型。模型同步只按指定映射，先备份并比较当前磁盘副本，编译 GBK 实际字节后落盘，再由用户手动加载。
4. clock.state 为 fresh、waiting、stale 或 error，market_time 是沪深300基准时间。停更和现价是否有效分开判断。盘后不因停更自动重启或切换接口。插件验收使用临时用户目录、假网页和假行情，覆盖启动、停止、错误服务、过期版本、手动检查和 15:30 边界。

## 纯行情命令

从技能目录运行，默认只访问 127.0.0.1:1690。脚本也可独立导入 QuoteClient，调用 health()、batch() 和 history()。指定地址时显式在子命令前传 --base-url，不读取通用版的地址或令牌变量。

~~~powershell
python -B -X utf8 .\scripts\guoxin_quotes.py health
python -B -X utf8 .\scripts\guoxin_quotes.py batch 000300.SH 510300.SH
python -B -X utf8 .\scripts\guoxin_quotes.py batch 510300.SH --period 1m --count 30
python -B -X utf8 .\scripts\guoxin_quotes.py history 510300.SH --period 1d --count 60
~~~

- /quote_health 核对 source=guoxin.iquant、version=1、ready=true 和 paths。404 或未声明能力时停在诊断层。按需只读核对 /health 的 api_version、runtime_ready、capabilities。旧服务的 /health 就绪也可能没有纯行情接口。不要自动重载或改接 1691、1693。
- /batch_ticks 一次至多 240 只。/batch_minutes、/batch_daily 一次至多 40 只，每只请求 1 至 65 根，原始价格，不填充、不订阅。data 按证券代码索引，missing 表示没有可用记录。Tick 的 count 不控制档数。bidPrice、askPrice、bidVol、askVol 各最多五档，快照存在但四组数据不足五档有效正值时列入 incomplete_depth，保留原有档位，不补零。Tick 与分钟必须有完整时间，日线日期仅标识交易日。按北京时间核对日期、最新时点和实际条数。
- /quotes/history 单只历史查询，count 为 1 至 9999，支持周期、起止时间和复权，默认 none。fill_data 和 subscribe 均为 false。skipped_invalid_time 为缺有效时间而跳过的记录数。缺数据不能补零或猜测。CLI 成功退出 0，未就绪、空数据、缺证券、五档不全或历史时间缺失退出 2，连接或协议错误退出 1。即使退出 0 也要复核窗口覆盖。
- 原网页 big_qmt_bridge_client.py 与 templates/big_qmt.html 通过 启动桥接网页.ps1 提供 1691。原 /market、/tick 带购买能力，/history_data 默认填充，不能隐式作为纯行情接口的回退。只读脚本限制自身请求，不能关闭模型内的条件任务和交易写表。
- 如需要 CSV，用本协议返回的记录展开并保留证券、时间、周期、复权和缺失说明。不要把国信响应送进通用版解析器。

## 分钟线核验

国信 1690 从 `20261219_iquant_minutes_v2` 起，`/quote_health` 的 `minute_quality_version` 为 1。纯行情批量 1m 与单只 1m、5m 的 `minute_quality` 按证券列出问题，CLI 有提示时返回 2。查询命令示例（日期换成目标交易日）：

~~~powershell
python -B -X utf8 ./scripts/guoxin_quotes.py health --expect-build 20261219_iquant_backfill_v4
python -B -X utf8 ./scripts/guoxin_quotes.py history 600519.SH --period 1m --count 300 --start-time 20261218090000 --end-time 20261218150000
~~~

- `after_close_zero_volume` 表示 15:00 之后的零量记录已另存到提示里的 row，不再挤占最近 N 根。盘中零量记录及有量的盘后记录保留。需要精确交易时段时显式传起止时间，检查返回窗口。
- `no_1500_bar` 表示已收市且查询覆盖收盘时，最后一根 1m 停在 14:59。先看首尾、午间边界和同日 5m，不能自行平移一分钟。`close_mismatch` 表示尾盘价和同日同复权日线收盘价不同。两种情况都保留原价，禁止作为已验证的收盘信号。
- `close_unverified` 表示日线缺失、核验失败或无法确认收市等。`audit_unavailable` 表示旧服务没有质量信息。无告警也不能证明每个交易日完整，尤其检查跨日查询有无整天缺失。休市使用明确的交易日，勿将周六当天当作缺口。
- 先对比原生时间字段与索引、同口径日线、逐日分钟记录和终端本地历史覆盖，再区分历史缺口与桥接转换问题。原生缓存有差异时不得改写成交价、补零、拿盘后快照拼接收盘线或回退其他行情源。需要补数据时，须在授权范围内按缺失证券、日期和周期补下载，随后重新回读验收。

## 按需补线

休市补线需核对实际运行版本。v3 周六实测出现 queued 后直接 expired，表示模型没有取走请求，不能据此判断券商已下载。v4 将补线和交易定时器分开，已登记的补线仅由同一编号的工作线程处理一次。国信 iQuant 实机已确认 v4 在周六通过外部请求触发了原生下载，仍须逐次核对回包和目标日期。

从 `20261219_iquant_backfill_v3` 起，先核对 `/quote_health` 的 build、ready 和 paths。只有原生函数可用时才会声明 `/quotes/backfill`。普通 history、batch、插件诊断和网页刷新均不会下载。用户明确要求补线后，可在本机用 Python 3.12 调用以下命令，把代码和日期换成已授权的目标。

~~~powershell
python -B -X utf8 ./scripts/guoxin_quotes.py health --expect-build 20261219_iquant_backfill_v4
python -B -X utf8 ./scripts/guoxin_quotes.py backfill 600519.SH --date 20261218 --period both --wait 30
~~~

- Python 入口为 `QuoteClient().backfill("600519.SH", "20261218", period="both", wait=30)`。一次只处理一只沪深股票、一个已收市交易日。需有该日唯一有效日线，核对 QMT 基准已到目标收盘。周末可以指定之前的交易日。多个目标按顺序处理。
- `--period 1m|5m|both` 指需要回读的周期。国信 iQuant 数据管理提供 1 分钟基础数据。客户端先查现有行情，通过即返回 `cached`。有缺口才对本机 127.0.0.1:1690 发一次带专用请求头的 POST。v4 按请求编号启动单次工作线程，独立于交易监控定时器，只调用一次 `download_history_data(code, "1m", day, day)`，5 分钟直接回读终端数据。不要请求全市场，不在普通 GET、健康检查或交易路径中触发补线。
- 入队 `queued`、调用中 `running`、已调用 `submitted` 和回读通过 `verified=true` 分开。相同目标 60 秒内复用原请求。排队 10 秒未被认领则 `expired`，不得冒充下载完成。不同目标繁忙时返回 429。默认轮询 30 秒，可设 1 至 120 秒，网络请求另受连接超时限制。
- 单日是提交参数和回读范围。国信底层可能自动向前补该证券的历史缺口。2026 年 12 月 18 日的两只股票在数据管理窗口以单日提交，原生回包覆盖 9 月 21 日至 12 月 18 日。v4 外部补线也可能收到前一交易日的部分记录并改写本地历史量。实际范围须查看下载日志，不承诺磁盘只写目标日。
- 1m 按 09:31 至 11:30 和 13:01 至 15:00 的分钟结束时标检查，5m 对应 48 根。检查价格、收盘和质量告警，both 逐窗核验开高低收与成交量。若只缺 14:58 或 14:59 中的一个或两个时标，必须保留 15:00 且通过全部 48 个 5 分钟窗口的价量核验。此时即使仅请求 1m 也会额外只读复查 5m。不会补造分钟。
- 单独出现 09:30 记录时，核对它是否与 09:31 至 09:35 一起构成首个 5 分钟窗口。其余按结束时标分组，不能按每五行切片。只查 1m 时也会额外只读核对 5m。保留原始 09:30 记录，核对全部窗口的开高低收和成交量后才允许通过。只有 09:30 至 14:59、缺失 11:30 或 15:00 的旧缓存仍不通过。
- 查看 after 中的 full_grid、has_0930_bar 和 missing_auction_times。241 根含 09:30 的结果可通过核验，has_0930_bar 为 true，full_grid 为 false，后者只标记精确匹配常规 240 根或 48 根的结果。verified 表示上述核验通过，不能据此认定满 240 根或累计成交量、成交额与日线严格一致。依赖完整时标的消费者仍需检查 full_grid。其他时标缺失、重复、价格异常或聚合不符时不返回已验证的 data。
- 退出码 0 表示回读核验通过，2 表示未通过，1 表示参数、连接或协议异常。超时先用 history 只读复核，不循环 POST。若 iQuant 的 XtClient_datasource 日志显示 `prepareDownload is not end`，核对先前下载任务进度和该请求编号的实际回包，待空闲后再按缺口处理。不能据此停止已有任务、重启终端或改写本地行情文件。
