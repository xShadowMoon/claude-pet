# 核心模块导航

本目录负责同一只桌宠与 Claude、Codex 的联动。

| 模块 | 用途 |
| --- | --- |
| [__init__.py](__init__.py) | 维护双助手桌宠的包标识和版本号 |
| [ambient.py](ambient.py) | 感知电脑空闲、CPU 忙碌并触发健康提醒 |
| [animator.py](animator.py) | 解码、缩放并复用角色 GIF 动画 |
| [antigravity.py](antigravity.py) | Antigravity / Gemini 额度采集：本机 CLI/桌面端 RPC 自动探测与可选 Google OAuth 后台直连 |
| [approval.py](approval.py) | 展示 Claude 权限确认、提问和计划审批卡片 |
| [bubble.py](bubble.py) | 绘制角色气泡及每轮用量提示 |
| [claude_auth.py](claude_auth.py) | 按 环境变量 → 凭据文件 → Windows 凭据管理器 的顺序找 Claude 登录令牌，只读 |
| [codex.py](codex.py) | 读取 Codex 会话状态，主动查询账户额度并处理缓存 |
| [codex_rpc.py](codex_rpc.py) | 起本机 codex app-server，只发查额度请求，不开对话 |
| [codex_stats.py](codex_stats.py) | 增量汇总 Codex 历史用量并防止重复计数 |
| [common.py](common.py) | 提供共享路径、时间金额格式、主题配色与可选外部代理 |
| [hud.py](hud.py) | 绘制头顶动态多提供方额度血条（Claude / Codex / Gemini 等） |
| [panel.py](panel.py) | 按助手分组展示额度、会话与历史统计，及其它额度与代理设置 |
| [server.py](server.py) | 接收本地 hooks、审批请求和遥控事件 |
| [providers/](providers/__init__.py) | 额度来源插件：Claude、Codex、Antigravity (Gemini)、DeepSeek、自定义接口（支持 POST/预设/通用提醒） |
| [secret_store.py](secret_store.py) | 存 API 密钥与 OAuth 令牌：Windows 凭据管理器，拿不到就放 data/（不进 git），不显示明文 |
| [sessions.py](sessions.py) | 追踪各会话状态并优先展示待确认任务 |
| [states.py](states.py) | 定义角色动作和事件到表情的映射 |
| [sync_hub.py](sync_hub.py) | 多设备同步中心：只收局域网 / Tailscale、要密钥、按回复哈希跨设备去重 |
| [cc_status.py](cc_status.py) | 只读 ~/.claude/sessions/<进程号>.json（进程号还活着、启动时间对得上才信），hook 漏掉“等你确认”时补上 |
| [strip.py](strip.py) | 屏幕顶部额度条：事件驱动刷新，每个来源一格，悬停展开，可拖动，全屏时自动藏 |
| [sysinfo.py](sysinfo.py) | 采集 CPU、内存、显卡、磁盘和网速 |
| [usage.py](usage.py) | 获取 Claude 额度，汇总本机和桌面版的 token 与估算费用（每日汇总永久保留）、价格表 |
| [usage_cli.py](usage_cli.py) | 令牌不能用时跑一次命令行版 `/usage` 读额度，顺带让 Claude Code 自己续期 |
| [window.py](window.py) | 协调桌宠渲染（脏帧降载）、物理交互、悬停血条与多助手 |
| [winutil.py](winutil.py) | 处理 Windows 窗口定位、进程关系、监听端口反查和单实例锁 |

窗口入口是 `window.py`；完整面板在 `panel.py`。角色动作配置见 `states.py`，素材使用边界见上级 [CREDITS.md](../CREDITS.md)。
