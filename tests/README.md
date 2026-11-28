# 回归测试导航

先按主说明安装运行依赖，在仓库根目录执行：

```powershell
python -m unittest discover -s tests -v
```

| 测试文件 | 验证内容 |
| --- | --- |
| [test_codex.py](test_codex.py) | 验证 Codex 事件解析、主动刷新、额度格式兼容与失败回退 |
| [test_codex_rpc.py](test_codex_rpc.py) | 验证查 Codex 额度只发额度请求、不替你批准任何东西 |
| [test_codex_stats.py](test_codex_stats.py) | 验证历史统计的去重、日期范围和缓存恢复 |
| [test_sync.py](test_sync.py) | 验证多设备同步：密钥、只收局域网、跨设备去重、上报器只发数字 |
| [test_quota.py](test_quota.py) | 验证额度：凭据来源顺序、过期、401 后重读、429 退避、命令行兜底解析（含真实 /usage 输出和重新登录提醒）、旧数据过期 |
| [test_stats.py](test_stats.py) | 验证统计：桌面版记录、标题优先级、永久汇总、未计价、本月 / 全部、热力图连续天数、价格表 |
| [test_agent_codex.py](test_agent_codex.py) | 验证上报器读 Codex 新旧两种用量格式，同一次请求不重复算 |
| [test_providers.py](test_providers.py) | 验证额度来源插件：统一格式、Claude / Codex 包装、DeepSeek 余额和低余额提醒、自定义接口、密钥存放 |
| [test_strip.py](test_strip.py) | 验证顶部额度条：格子内容、灰色原因、顺序和隐藏、位置、全屏时藏起来 |
| [test_live.py](test_live.py) | 验证实时信息：上下文占用、缓存倒计时、tok/s、状态文件兜底、额度走势和本周预测 |

这些测试使用临时记录与本地传输替身，不会向 Claude / Codex 发起模型请求。GUI 运行依赖仍须安装，因为会话模块使用 Qt 信号。没有屏幕的环境（比如云端）先设 `QT_QPA_PLATFORM=offscreen`。
