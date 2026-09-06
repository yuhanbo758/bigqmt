# 原项目文件保留核验

2026-09-05整理前后以下8个原文件SHA256完全一致。路径相对于原项目根目录；这些文件不属于通用版的运行依赖。根目录仅更新AGENTS.md和SHARING.md。

| 原文件 | 整理前后相同的SHA256 |
| --- | --- |
| big_data_qmt_app.py | `51dbdd4cb0c690c31afa9e45a8d18f804143b20aad15ab811412116b1ccd1afd` |
| big_qmt_bridge_client.py | `85fb83c6a44b55428c247e22b77a544e7436b609d7319168318b78520bb9b551` |
| test_big_data_qmt_app_bridge.py | `d1927e9a61bc6b981a0979c10b5de6df4b92d736d4ca31c941ae2f9bf4457e58` |
| test_bridge_trade_contract.py | `4961dc45c9e47425f2841cf494bf095e27625ed12b2c842fabf1705765c29bbf` |
| test_external_qmt_bridge.py | `a471c10645f5c4e341ecac2f1ed18ef8b0159ddff21731d9e3903f120437ef6e` |
| test_live_qmt_bridge_e2e.py | `bb578ef6d2a9e1743eeebd1cfa6e6b777bf5afa5a524514cefe64dd4895d670c` |
| validate_bigqmt_bridge_source.py | `ed6bc330c523e61cbae85f118f2cce0d7c0df729387714af4d23adaab2ce4de2` |
| templates/big_qmt.html | `02285418d3572f44640344d4871324f2a2ce6224eeb4cbd75e03f747a3ec6a4a` |

本次未启动真实大QMT服务、未部署模型、未连接或修改正式数据库。哈希核对证明上述源码及模板保持不变，不将其解释为柜台运行证据。
