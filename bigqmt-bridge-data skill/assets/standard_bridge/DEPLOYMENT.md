# 配置与部署

服务端在大QMT内加载，不能在外部Python中直接启动。优先在 Python 3.12 验证。源码和首行均为 UTF-8，部署副本转 GBK 并更改首行；外部文件均UTF-8。默认127.0.0.1:1693，无自动备用端口。

部署者在自己的副本配置以下值，勿将个人配置保存回Skill：

- ENABLE_NORMAL_ACCOUNT / ENABLE_CREDIT_ACCOUNT：普通和信用独立开关，默认False。
- NORMAL_ACCOUNT_ID / CREDIT_ACCOUNT_ID：默认空，启用对应通道后填写；外部仅传别名。
- DB_PATH：默认空，纯行情和dry-run可为空；真实交易及账本需独立SQLite绝对路径，父目录预先存在。
- BRIDGE_ALLOW_LIVE_ORDERS：默认False，开启仍需请求确认及原生交易日/时段门禁。
- BRIDGE_ACCESS_TOKEN：与bridge_client.py的DEFAULT_TOKEN一致，不放URL或日志。
- RPC_TIMEOUT_SECONDS：默认60；完整客户端默认75秒，应给实际服务器等待时间留余量。
- TIMER_START_TIME：历史起点；init注册run_time，不依赖周末新Tick驱动。

验证后生成真正GBK字节副本，目标必须尚不存在。先创建部署目录，然后：

```powershell
python -B .\validate_source.py --deploy-output .\deployment\qmt_bridge_server.py
```

命令只写副本，不启动QMT、不覆盖已存在目标。加载前核对配置及GBK往返；修改磁盘文件后需重新加载实际模型。

健康接口应返回正确product/api_version/source_version，timer_count持续增长且rpc_ready=true；首次回调有日志。HTTP存活、runtime_ready=true或timer_registered=true单独都不能证明原生RPC有效。

10048表示端口被占用，先核对监听和旧实例。不要通过改备用端口误连其他服务；完整退出QMT可能影响其他模型，应由部署者决定。模型stop在实际客户端是否触发需验证，不能把隔离stop测试当作所有重载行为的保证。

真正提交订单前核对用户授权、账户、行情时点、资产/可卖量、交易日和时段。日志中passorder_called不代表柜台接受或成交。信用操作类型必须显式确定；模板不自动融资拆单。

共享时仅发送已清理的源码与文档，不包含账号、令牌、数据库、日志和个人成交。静态通过后仍需在目标券商客户端分层验收。
