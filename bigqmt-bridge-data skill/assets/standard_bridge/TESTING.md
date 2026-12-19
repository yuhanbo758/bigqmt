# 隔离验证与实际验收

在生成目录执行：

```powershell
python -B -m unittest discover -s . -p 'test_*.py' -v
python -B .\validate_source.py
```

测试使用假ContextInfo、假账户、拦截passorder、临时SQLite和本机临时HTTP端口。测试发现不运行example或check_runtime的网络入口，生成目录无需Skill和父项目模块。复制后应重新运行，不能继承模板来源项目的历史柜台验收结论。

覆盖行情参数、账户开关、普通/信用操作码、预演/真实门禁、同号参数冲突、持久请求、超时/重入、部分/重复成交、路由歧义、事务回滚、查询恢复、生命周期、长轮询/SSE及HTTP断线。

validate_source.py只编译不执行被检查文件；请用 Python 3.12 执行离线测试及验证，核对 validation_py312.json 中的 native_python312 和 passed。额外的 3.6 语法检查只用于向后兼容。服务端另做GBK字节往返与编译；实际柜台行为不由编译证明。部署者可使用目标QMT的pythonw运行文件式校验，确认报告时间与源码哈希已更新。

实际服务诊断仅在已有访问授权后执行：

```powershell
python -B .\check_runtime.py --output .\runtime_check.json
```

默认检查行情、已启用账户和dry-run，监听有界事件；不发可成交订单。可选--weekend-order-gate仅在本机周末且真实报单关闭时验证拒单，不改变开关或绕开周末门禁。没有DB_PATH时无法证明账本，空事件流无法证明业务回推。

实际交易需要独立验收提交、柜台委托、原始成交回调、账本落地和请求号关联。遇到游标缺口按API.md及TRADING_AND_EVENTS.md对账；不生成假成交写进正式库。模板未保证券商支持全部信用操作、历史缓存完整或停止模型一定清理后台线程。
