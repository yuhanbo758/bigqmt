# 桥接项目开发与交付

生成模型时先按[原生文档索引](../docs/索引.md)查接口，按[模型与外部调用示例](native-bridge.md)区分 1690 和 1693。接入交易功能时另查[账户字段和回调恢复](native-trading.md)。

## 生成后如何定制

独立生成时以本技能 assets/standard_bridge 的清单为准；生成器、Skill测试及使用说明为配套新增内容。根目录的旧桥接、网页和执行器不参与模板生成或后续同步。

先根据用户当前需求确定：只做外部客户端还是完整服务端；普通/信用账户及直接报单边界；行情周期和目标日期；事件保存方式；独立库的部署配置。已有答案直接使用，不要求用户在聊天粘贴账号或密钥。

使用generate_bridge.py在新目录输出模板，审阅并修改目标副本。脚本不适用于覆盖已有项目；对已有项目按接口和差异逐处修改，保留原业务代码。默认不带网页、外部执行器、条件交易或私人策略。

模板中的两个客户端职责不同：Skill scripts/qmt_bridge_client.py专供只读取数与CSV；生成的bridge_client.py提供完整HTTP交易和事件方法。不要因前者没有order而声称本Skill不支持生成交易代码。

## 完整客户端用法

下列代码在生成目录运行；订单示例为参数预演，不写库、不向柜台提交。证券、价格、数量是虚构请求，真实交易必须替换为用户指定并已核对的参数。

```python
from bridge_client import BridgeClient
client = BridgeClient()
health = client.health(['account_query', 'direct_order'])
assets = client.assets('normal')
positions = client.positions('normal')
preview = client.order(stock_code='600000.SH', account_type='normal', action='BUY',
                       price=10.0, volume=100, user_order_id='example-stable-request-001',
                       strategy_name='http_bridge', dry_run=True)
```

健康能力不等于账户启用或真实交易权限。预演仅验证参数，不核验资金/可卖数量/券商资格。执行真实请求前，先核对部署账号对应的别名、行情时点、交易日/时段及资产/持仓/风险约束。不得为了周末测试绕过门禁或编造成交。

真实请求使用相同参数的`dry_run=False`与`confirm_live_order='LIVE_ORDER'`，命令行示例另要求`--live-order`和`--confirm-live-order LIVE_ORDER`同时存在。先做完授权范围内的可审阅代码与预演，再按用户已有执行授权决定是否运行；不要把模板中存在真实参数当成自动执行指令。

信用账户需要显式op_type，参照模板的OP_TYPES及部署端官方枚举确认操作含义和权限。账户默认关闭，不能回退到普通账户。模板不进行自动融资拆单或净额对冲。

## 委托、成交与请求号

```python
request_id = 'example-stable-request-001'
request = client.orders(account_type='normal', request_id=request_id)
broker_orders = client.orders('normal')
broker_trades = client.trades('normal')
ledger = client.ledger(request_id=request_id, account_type='normal')
```

带 request_id 的 orders 读取持久化请求，未带时查询柜台。区分 user_order_id、柜台 order_id、逐笔成交字段 deal_id、broker_remark 和事件 event_id。外部用户号仅通过路由关联，不能用事件游标或委托号防重多笔成交。

DB_PATH必须是部署者指定的独立SQLite路径，父目录预先存在。schema拒绝其他应用库，不迁移私人账本。首次报单前写请求路由；unknown/submitting不能因重启就重报；只有严格匹配的回调/查询恢复才能改变归账事实。完整约束见模板TRADING_AND_EVENTS.md。

## 独立回推消费者

```python
# 仅示意消费；建立监听不会触发订单。
batch = client.events(timeout=10)
for event in batch['data']:
    process(event)  # 用户自己的幂等处理函数，业务提交成功后才保存游标
save_cursor(batch['stream_id'], batch['next_event_id'])

for frame in client.events_sse(max_seconds=30, heartbeat=5):
    print(frame)  # 示例展示原始帧；生产实现应区分下面的类型
```

process/save_cursor是用户应用待实现函数，不是客户端自带方法。生产实现至少要处理：

- `stock_order`、`stock_trade`、`order_error`分别描述委托、成交及错误，账户/持仓变化也可回推。按data中的request_id关联该桥接订单，未匹配事件不得强行归属。
- `bridge_cursor`仅为游标心跳；`bridge_gap`或长轮询history_truncated表示不完整。stream_id变化表示服务实例改变。
- 持久化游标应在下游业务成功后完成；收到重复事件允许幂等消费。不能仅保留数字游标跨实例续读。
- 成交事件的ledger_status需要核对；written/duplicate/unresolved分别对应本地账本处理结果。SSE事件数量不能替代账本查询。
- `reconciliation`恢复源自柜台查询，不冒充原始回调；发生缺口通过orders/trades/ledger对账。未确认结果停止自动重报。

不要把process尚未完成、缺口尚未处理的示意片段直接当生产消费者。简单查看事件使用模板example_events.py，需持久化时实现本地游标/事件存储并增加断线、重启、重复消费测试。

## 验证层级

1. 使用 Python 3.12 实际运行生成项目测试，检查 native_python312、3.6 语法兼容、GBK 往返和导入无副作用。
2. 隔离测试覆盖账户开关、普通/信用op_type、预演、同号冲突、超时、防重入、部分/重复成交、路由歧义、回滚、SSE、HTTP断线。
3. 实际服务只读检查health版本/心跳、数据时间与账户配置；默认不发真实订单。
4. 实际交易验收需要用户相应授权和配置，分别记录预演、提交、柜台状态、原始回调与持久账本。不复制来源项目历史成交作为新部署证明。

周末可检查缓存、账户读取、预演、连接和关闭报单门禁；不能保证实际成交。10048端口冲突先核对旧实例，完整重启会影响其他模型，不能自动杀QMT进程。长期运行、券商资格和原生停止释放端口需在目标部署验证。
