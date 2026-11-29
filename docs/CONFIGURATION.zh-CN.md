# 配置与联动指南

[English](CONFIGURATION.md) | **简体中文**

## 1. 接入 Claude Code（Hooks 与状态栏）

便携版双击根目录 `install-hooks.bat`（源码版运行 `scripts\install-hooks.bat` 或 `python -m petapp.install_hooks`）。写入 `~/.claude/settings.json` 前会自动备份原文件，共安装三项：

- **15 条后台状态 hook**：覆盖会话开始/结束、发消息、工具调用/失败、通知、子助手、压缩上下文、回合完成与任务完成；全异步执行，桌宠未运行时恒返回 `0`，不影响 Claude Code。
- **桌宠审批 hook**（`PermissionRequest`）：权限确认时在桌宠上方弹出审批卡片，可直接点允许/拒绝。
- **终端状态栏**：展示当前模型、上下文占比、5 小时与本周额度，并把官方额度同步给桌宠（若你已有自定义状态栏则不会覆盖）。

### 常用参数

```bash
python -m petapp.install_hooks --project        # 仅写入当前项目的 .claude/settings.json
python -m petapp.install_hooks --port 50000     # 自定义本地事件端口
python -m petapp.install_hooks --no-approve     # 不安装审批卡片 hook
python -m petapp.install_hooks --no-statusline  # 不安装终端状态栏
python -m petapp.install_hooks --show           # 仅预览将写入的 JSON，不改文件
python -m petapp.install_hooks --remove         # 仅卸载本桌宠写入的条目
```

## 2. 额度来源与代理

点击面板来源栏最右侧的 **`＋`** 按钮，可开关与配置各外部来源：

- **Codex**：在 **⚙ 设置 → 🔌 联动与同步** 中开关。通过本机 `~/.codex/sessions` 与官方 `account/rateLimits/read` 读取，无需额外 API Key；关闭后自动从来源栏与顶部额度条隐藏。
- **Gemini (Antigravity)**：运行 `agy` CLI 或桌面端时通过本机回环 RPC 零配置读取；可选点击“登录 Google”走 PKCE 授权，关闭 CLI 后仍可持续刷新。
- **DeepSeek**：粘贴 API Key（存 Windows 凭据管理器，不写日志不回显明文）。多币种时优先展示有余额币种，自动隐藏 `0.00` 币种且不误报低额提醒。
- **自定义接口**：内置 OpenRouter / NewAPI / 硅基流动 / Kimi 预设，支持 `GET` / `POST`、自定义请求头、JSON 路径、重置时间路径与实时测试连接。
- **全局代理与提醒**：支持单独配置外部接口代理（不影响本机 RPC 与局域网同步），并可自定义低额度阈值与回满提醒。

## 3. 多设备用量同步

1. 在主电脑的 **⚙ 设置 → 🔌 联动与同步** 中开启 **同步中心**，点 **🔑 地址密钥** 查看地址和密钥。
2. 在另一台电脑运行 `agent.bat`（或 `python -m petapp.agent`），填入局域网或 Tailscale 地址与密钥。
3. 仅上报匿名消息哈希、模型名、token 数与最末级项目名，绝不上传对话内容、代码、完整路径或登录凭据。

## 4. 命令行遥控（`pet.bat` / `python -m petapp.pet_cli`）

```bash
pet.bat focus                  # 开启番茄专注计时
pet.bat rest                   # 切到休息状态
pet.bat done "编译过了"         # 庆祝并显示自定义气泡
pet.bat say "喝口水"            # 显示自定义气泡
pet.bat run pytest -q          # 跑命令并根据退出码切换庆祝/晕倒
pet.bat panel settings         # 打开指定面板页（quota / sessions / stats / system / settings）
pet.bat usage                  # 打印当前额度与今日统计
pet.bat sessions               # 打印当前活跃 Claude / Codex 会话
pet.bat widget 构建 通过 600    # 在会话页挂载一个临时自定义小组件
```

## 5. 环境自检（`check.bat` / `python -m petapp.check`）

一键检查 Python 环境、依赖、素材、hooks、本地端口（`127.0.0.1:47828`）连通性，并触发一次端到端挥手测试。
