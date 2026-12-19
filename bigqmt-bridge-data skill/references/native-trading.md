# 账户查询、交易与回调桥接

只在请求涉及账户、交易或成交回推时使用。本页对应[通用模板](../assets/standard_bridge/qmt_bridge_server.py)及其[交易与事件协议](../assets/standard_bridge/TRADING_AND_EVENTS.md)。国信行情客户端不经这些路径。只取行情时不注册账号，不开放交易路由。

## 只读查询与字段

按[交易函数](../docs/交易函数.md)和[数据结构](../docs/数据结构.md)核对目标券商。模板由 call_qmt 调度到 QMT 回调线程，使用内置全局函数 `get_trade_detail_data(account, native_type, kind)`。从已配置账户映射解析账号和原生类型，不信任外部传入的任意账号。下面是模板 normalize_detail 的部分字段，原生对象属性和 HTTP 字段分列。

| GET 路由 | kind | 原生字段 | 返回字段，顺序对应 |
|---|---|---|---|
| /assets | account | m_dBalance、m_dAvailable | balance、available |
| /positions | position | m_nVolume、m_nCanUseVolume | volume、available |
| /orders 无 request_id | order | m_strOrderSysID、m_nOrderStatus、m_nVolumeTotalOriginal、m_nVolumeTraded、m_strInsertDate | order_id、order_status、volume、traded_volume、trade_date |
| /trades | deal | m_strOrderSysID、m_strTradeID、m_strTradeDate、m_nVolume、m_dPrice、m_dTradeAmount | order_id、deal_id、trade_date、volume、price、trade_amount |

持仓、委托、成交按 m_strInstrumentID 和 m_strExchangeID 组成 stock_code，避免重复后缀。白名单输出，缺失数值保留 null。可用资金、可卖数量即使同名也要分别注明单位。GET /orders 带 request_id 查询持久化请求，不能据此推断已查询柜台。区分查询失败、账户未启用与确实无记录。

## 报单边界

先确认唯一执行方。中转方只提交可幂等领取的请求，直接执行器才调用原生报单。使用已有项目时先查其执行器和账户规则，不能额外生成第二套报单入口。通用模板默认关闭实盘，POST /trade/order 默认预演。离线测试使用假柜台和临时库。

按[枚举常量](../docs/枚举常量.md)核对账户、证券、方向、报价和数量单位。原生位置参数顺序为 `passorder(opType, orderType, accountid, orderCode, prType, price, volume, strategyName, quickTrade, userOrderId, ContextInfo)`。模板的 1101、11、2 分别对应 orderType、prType、quickTrade，属于该实现选值。传给 userOrderId 的是 broker_remark，保留它与外部 request_id 的关联。不要将这些值当成其他模型的默认参数。

调用返回 None 或 0 时保留请求与预占，等待委托或成交查询确认。超时后先按原请求号对账。撤单需另核对原生标识、账户、交易日、权限与终态，模板未提供通用撤单路由。

## 回调与恢复

按[成交回报实时主推函数](../docs/成交回报实时主推函数.md)核对签名。需要账户主推时在初始化中按授权使用 ContextInfo.set_account(account_id)。模板模块级入口如下。

- `account_callback(ContextInfo, accountInfo)` 和 `position_callback(ContextInfo, positionInfo)` 更新账户与持仓视图。
- `order_callback(ContextInfo, orderInfo)` 处理委托状态，`deal_callback(ContextInfo, dealInfo)` 处理逐笔成交。两者到达顺序不固定。
- `orderError_callback(ContextInfo, orderArgs, errMsg)` 收集脱敏错误。仅凭异常或缺回调不能判定柜台未受理。

生成恢复逻辑时，按账户、柜台交易日和唯一成交身份去重，复核证券、方向、归属、委托号、量价金额。成交先到且无法唯一关联时保留原始事实待核。部分成交逐笔入账，保证凭证、剩余量和相关账本事务一致。断线后按[事件协议](../assets/standard_bridge/TRADING_AND_EVENTS.md)恢复 /events 或 /events/stream 游标，并用柜台查询与 /trade/ledger 对账。event_id 只用于事件顺序，同一 order_id 可能对应多个 deal_id。

## 信用额度

这是扩展需求，模板没有现成的额度查询路由。参照[单券信用额度查询](../docs/交易函数.md#单券信用额度查询)，核对 `query_credit_opvolume(accountId, stockCode, opType, prType, price, seq, ContextInfo)` 和模块级 `credit_opvolume_callback(ContextInfo, accid, seq, ret, result)`。

按账号和 seq 关联请求，保存查询时的证券顺序、价格、业务类型和有效期。遵守单次上限与限频，不在原生回调线程阻塞等待。先核对 ret，再按券商实际结构和单位解读 result。超时、错号、迟到或无法解析时返回明确的未知状态，不能据此认定可融资。用脱敏样本覆盖回调乱序、重复、失败和超时，按[开发与交付](building.md)隔离验证。
