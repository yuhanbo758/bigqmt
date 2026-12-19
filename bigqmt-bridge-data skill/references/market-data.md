# 大QMT桥接行情数据

仅通过已有服务读取原生ContextInfo行情。客户端单文件位于本Skill的 `scripts/qmt_bridge_client.py`，不依赖项目模块、Flask、pandas或xtquant；导入不访问网络。

## 先核对合同

默认连接 `http://127.0.0.1:1693`，不扫描或自动切换端口。本页的 qmt_bridge_client.py 只支持通用版：`product=qmt_bridge_standard`、`api_version=1`。国信 1690 使用单独的 [只读入口](guoxin.md)，禁止改端口混用。

每次行情方法自动先检查产品、API、`market_data`能力、`runtime_ready=true`和`rpc_ready=true`。缺少RPC心跳同样停止，提示更新/重载服务；单独health可输出未就绪诊断，但CLI返回非零。不要求启用账户或配置数据库，纯行情双账户关闭即可。

- `/tick`和`/market`都返回原始Tick字典，位于响应的`data`，没有`chart`、`tick`顶层业务键或`buying_power`。
- 日内分钟线走`/history_data`的`period=1m/5m`；这不是旧版分时图接口。返回数据可能来自较早缓存，必须核对日期。
- 所有证券须显式带市场后缀，例如`000001.SH`为指数、`000001.SZ`为另一证券，不能自动猜市场。
- 数量count为1至10000的整数；不将0或负数静默回退。

## 取数步骤

1. 根据现有上下文确定证券、周期、字段、范围、复权和输出格式；关键的数据目标日期不明确时先说明，不默认当天就是交易日。
2. health核对实际运行合同，再调用最小行情接口。客户端每次方法也会自动校验，不能只在CLI检查。
3. 历史默认`fill_data=false`、固定`subscribe=false`，不下载、不补写本地缓存。仅用户要求填充时用`--fill-data true`，并记录该口径不能用来审计缺口。
4. 检查返回代码、周期、字段、复权/填充元数据与请求一致；输出`quality`行数和时间范围。空数据进入警告，批量空标的进入errors，不作为成功样本静默丢弃。
5. 若用户指定了目标完成交易日，使用`--expected-latest-date YYYYMMDD`检测最新数据是否过旧。这只核对日期下界，不证明逐日连续、盘中分钟时刻完整或数据就是当前最新。
6. 汇报来源、抓取时间、行情时间范围、失败/陈旧标的及缺失字段。历史为空可能是缓存缺失、权限或参数问题，不能仅因周末解释为正常；禁止未授权自动下载。

## 位置与配置

从当前技能目录解析脚本位置，不硬编码某人的用户名或项目路径。在Skill根目录执行PowerShell示例：

```powershell
$client = Join-Path (Get-Location) 'scripts/qmt_bridge_client.py'
python -B -X utf8 $client health
python -B -X utf8 $client tick 000001.SH
python -B -X utf8 $client market 600000.SH --output .\snapshot.json
```

默认地址可由`BIG_QMT_BRIDGE_BASE_URL`或`--base-url`覆盖；禁止含用户名密码、查询参数、路径或片段的base-url。默认超时75秒，必须大于服务端默认60秒RPC等待；若部署者修改了服务端等待时间，客户端还需留出余量。

令牌通过调用方`BridgeClient(token=...)`或本机`BIG_QMT_BRIDGE_TOKEN`提供，只放入`X-QMT-Bridge-Token`请求头。不要让用户在聊天发送令牌，不放入URL、命令行参数、日志或输出元数据；不自动跟随重定向。

## 历史与批量

```powershell
python -B -X utf8 $client history 600000.SH --period 1d --count 60 `
  --fields open,high,low,close,volume,amount --dividend-type none `
  --fill-data false --output .\daily.csv --format csv

python -B -X utf8 $client history 600000.SH --period 5m --count 240 `
  --start-time 20260901093000 --end-time 20260904150000 `
  --expected-latest-date 20260904 --output .\minutes.json

python -B -X utf8 $client batch-history 000001.SZ 600000.SH 159915.SZ `
  --period 1d --count 120 --dividend-type front --format csv --output .\daily_batch.csv
```

日期与证券仅演示参数形式，实际范围按用户目标填写。历史字段默认open/high/low/close/volume，time由服务端索引生成；用户字段列表中的time会从原生字段请求中移除，输出行仍含time。字段与周期支持取决于实际大QMT数据权限，不宣称所有Level2周期可用。

JSON保存完整服务端信封并添加外部meta；`payload.data`为历史行列表。批量结果的`payload.rows`额外含stock_code、period、stock_name（服务端不提供名称时为空，不猜名字）。CSV只允许history和batch-history，旁边生成`.csv.meta.json`，记录请求、来源版本、抓取时间、覆盖范围和错误/质量警告。

CLI退出码：0表示接口/数据基本检查通过；1表示合同、网络、格式错误或批量全失败；2表示部分失败或空/陈旧/时间不明等质量警告。0也不表示连续性和交易可用性已经验证。

## 模块用法

将本Skill的scripts目录加入调用程序的模块搜索路径，然后：

```python
from qmt_bridge_client import BridgeClient
client = BridgeClient()  # 本机环境配置令牌时自动读取；不在示例内写密钥
snapshot = client.get_tick('600000.SH')['data']
result = client.get_history('600000.SH', period='1d', count=60,
                            dividend_type='none', fill_data=False, subscribe=False)
rows, quality = result['data'], result['quality']
long_rows, errors = client.get_many_history(['600000.SH', '510300.SH'], period='5m', count=5)
```

保留五档数组原貌，长度和空档以实际响应为准，不把每个档位当成时间序列。不猜测性转换中文编码、不把文本none改成空值。`meta.fetched_at`是UTC抓取时间；Tick没有可靠交易所时间时明确未知，不用抓取时间冒充。

拼接前统一代码、时区、时间粒度和复权口径；时间解析失败保留为空并标记，金额/量/价缺失不自动补零，滚动计算按证券分组。

## 排障与边界

- 连接拒绝：检查实际服务是否启动和端口，不归因于周末下单门禁。
- 10048端口占用：运行健康指纹若仍为旧stream_id，说明新模型可能未成功绑定。先停止对应模型并检查日志；完整重启QMT会影响其他模型，须由用户决定，不自动杀进程或切端口。
- HTTP正常但rpc_ready=false：核对timer_count是否增加、last_timer_at是否新鲜和RPC队列；延长HTTP超时不能修复回调不执行。
- 网络/响应中断不自动重试；健康或协议错误不继续行情分析。
- 当前通用服务端只监听本机。显式远程URL只适用于用户已经建立且兼容的安全访问通道；本取数流程不修改监听、防火墙或TLS配置。
- scripts/qmt_bridge_client.py只允许四个健康/行情GET路径。完整下单、账户和回推由本Skill生成项目的bridge_client.py提供，开发步骤见[开发与交付](building.md)。

## 离线验证

从Skill根目录执行：

```powershell
python -B -m unittest discover -s tests -p 'test_*.py' -v
```

测试使用假HTTP响应和临时文件，普通测试发现不连接运行中的QMT。实际取数必须处于用户授权范围内。接口详见[references/api.md](api.md)；行为评估案例见[evals/evals.json](../evals/evals.json)。
