# 通用大QMT桥接行情合同（API v1）

对照依据是技能 assets/standard_bridge的`qmt_bridge_server.py`、`bridge_client.py`及`API.md`。本文件描述HTTP自定义协议，不是大QMT软件的内置HTTP能力。服务端源码版本用于诊断，不硬编码成唯一允许的日期版本。

## 通用版客户端合同

以下合同仅取自独立模板，不将项目根目录实现作为适配来源。

| 项目 | 通用版 |
| --- | --- |
| 默认端口 | 1693，无备用端口 |
| 健康产品/API | qmt_bridge_standard / 1 |
| tick/market业务体 | data原始Tick字典；两接口相同 |
| 行情市场后缀 | 必须明确SH/SZ/BJ |
| 历史参数 | fill_data显式传递，subscribe固定false |

qmt_bridge_client.py 只支持标准合同，国信 1690 详见[国信行情](guoxin.md)，未实现旧版适配或自动探测其他端口。调用链为HTTP线程入RPC队列，再由大QMT回调线程调用ContextInfo。

## 健康接口

`GET /health`顶层字段包含status、product、api_version、source_version、capabilities、runtime_ready，以及支持心跳版本的rpc_ready、timer_count、last_timer_at、last_callback_at、rpc_queue_size、stream_id。

成功取数前要求product和API相符、market_data能力有效、runtime_ready与rpc_ready均为true。能力表示接口支持，不代表缓存完整；账号关闭不妨碍纯行情。rpc_ready缺失时不能证明定时器有效，本Skill拒绝原生取数并提示更新服务。

## 行情路径

| 路径 | 参数 | 成功响应业务体 |
| --- | --- | --- |
| /tick | stock_code | data为原始Tick字典 |
| /market | stock_code | 与/tick相同，无分时chart |
| /history_data | 下表 | data为行列表，包含索引生成的time |

不使用`/bridge/...`别名。返回状态必须success；HTTP200但status缺失/error也失败。接口不要求买卖权限。

| 历史参数 | 默认/约束 |
| --- | --- |
| stock_code | 六位数字及.SH/.SZ/.BJ，客户端转大写，不猜市场 |
| period | 1d；支持的周期由大QMT及本地缓存决定 |
| count | 60，范围1至10000整数 |
| fields | open,high,low,close,volume；time单独从服务端索引生成 |
| start_time/end_time | 原样传递；常用YYYYMMDD或YYYYMMDDHHMMSS |
| dividend_type | none，可显式指定front等原生支持值；返回值必须与请求相同 |
| fill_data | 默认false；true可能填充缺失，不能用于连续性审计 |
| subscribe | 强制false，true在客户端即拒绝 |

客户端逐项核对响应代码、周期、字段、复权、填充与订阅元数据，不静默兼容缺失字段。任何时候不调用历史下载接口。字段/缓存不支持、empty、stale必须报告，不自动降级到其他周期或行情源。

## 虚构结构样例

```json
{
  "status": "success",
  "stock_code": "600000.SH",
  "data": {"lastPrice": 10.0, "bidPrice": [9.99], "askPrice": [10.01]}
}
```

该样例只说明结构，不宣称实时价格或档位总数。快照中时间字段可能缺失；保留原值，不凭抓取时刻或周末日期补造行情时间。

历史信封结构示意：

```json
{
  "status": "success", "stock_code": "600000.SH", "period": "1d",
  "fields": ["close"], "dividend_type": "none", "fill_data": false, "subscribe": false,
  "data": [{"time": "20260105", "close": 10.0}]
}
```

`quality`是客户端附加，不是服务端字段。其first_time、last_time、warnings和continuity_verified提供基础覆盖诊断；`expected_latest_date`只做日期下界比较，不能证明分钟精确截止时刻、足量bar或逐交易日连续。

批量会保留已有行，并将空/陈旧/无法识别时间的标的放进errors。不同标的最新时间不能自然拼成统一横截面，研究者需按目标时间过滤。复权参数、fill_data、抓取UTC时间和运行版本同时保留在输出元数据。

## HTTP及编码

请求只用GET。X-QMT-Bridge-Token从模块参数或本机环境传递，不出现在URL或CLI参数中。不跟随重定向、不自动重试，不输出原始错误页。标准响应按UTF-8解码，不进行猜测性GBK转换；服务端部署GBK要求与外部HTTP编码是两件事。

客户端外部Python3.8+标准库；没有父项目依赖，不导入大QMT模型。75秒默认超时针对60秒默认RPC；配置更长的服务端等待时间时相应增加客户端余量。
