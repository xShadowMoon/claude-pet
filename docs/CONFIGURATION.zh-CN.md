# 配置与联动指南

[English](CONFIGURATION.md) | **简体中文**

## 1. 接入 Claude Code（应用内一键连接 / 命令行）

打开 **⚙ 设置 → 🤖 AI 与审批**（或首次启动的欢迎引导卡），点 **⚡ 一键连接** 即可完成接入，无需手动找 `.bat`。如需命令行操作，也可运行 `tools\install-hooks.bat` 或 `python -m petapp.install_hooks`。写入 `~/.claude/settings.json` 前会自动备份原文件，共安装三项：

- **15 条后台状态 hook**：覆盖会话开始/结束、发消息、工具调用/失败、通知、子助手、压缩上下文、回合完成与任务完成；全异步执行，桌宠未运行时恒返回 `0`，不影响 Claude Code。
- **桌宠审批 hook**（`PermissionRequest`）：权限确认时在桌宠上方弹出审批卡片，可直接点允许/拒绝。
- **终端状态栏**：展示当前模型、上下文占比、5 小时与本周额度，并把官方额度同步给桌宠（若你已有自定义状态栏则不会覆盖）。

### 常用命令行参数

```bash
python -m petapp.install_hooks --project        # 仅写入当前项目的 .claude/settings.json
python -m petapp.install_hooks --port 50000     # 自定义本地事件端口
python -m petapp.install_hooks --no-approve     # 不安装审批卡片 hook
python -m petapp.install_hooks --no-statusline  # 不安装终端状态栏
python -m petapp.install_hooks --show           # 仅预览将写入的 JSON，不改文件
python -m petapp.install_hooks --remove         # 仅卸载本桌宠写入的条目
```

## 2. 额度来源、顶部栏排序与代理

点击面板来源栏最右侧的 **`＋`** 按钮，可开关与配置各外部来源：

- **Codex**：在 **⚙ 设置 → 🤖 AI 与审批** 中开关。通过本机 `~/.codex/sessions` 与官方 `account/rateLimits/read` 读取，无需额外 API Key；关闭后自动从来源栏与顶部额度条隐藏。
- **Gemini (Antigravity)**：运行 `agy` CLI 或桌面端时通过本机回环 RPC 零配置读取；可选点击「登录 Google」走 PKCE 授权，关闭 CLI 后仍可持续刷新。
- **DeepSeek**：粘贴 API Key（存 Windows 凭据管理器，不写日志不回显明文）。多币种时优先展示有余额币种，自动隐藏 `0.00` 币种且不误报低额提醒。
- **自定义接口**：内置 **OpenRouter / NewAPI（OneAPI）/ 硅基流动 / Moonshot Kimi / 通用 OpenAI 中转（`credit_grants`）** 预设，支持 `GET` / `POST`、自定义请求头、JSON 路径、重置时间路径与实时测试连接。
- **顶部余额栏自由排序**：在 **⚙ 设置 → 📊 顶部余额栏** 勾选显隐并用 `↑/↓` 排序，或在顶部余额栏单元格上直接右键左移/右移/置顶。
- **全局代理与提醒**：支持单独配置外部接口代理（不影响本机 RPC 与局域网同步），并可自定义低额度阈值与回满提醒。

## 3. 应用内多设备用量同步

1. **主电脑**：打开面板 **⇄ 多设备同步** → 开启 **主电脑接收同步** → 点 **📋 复制配对码**（`http://<局域网或Tailscale IP>:47900 | <密钥>`，已自动过滤 `169.254.x.x` 无效虚拟网卡）。
2. **副电脑**：打开面板 **⇄ 多设备同步** → 将配对码直接粘贴进 **主电脑地址** 输入框（自动拆分填入地址和密钥）→ 点 **🔌 测试** → 点 **💾 保存并同步**；地址填错可随时在界面里直接修改。
3. 如另一台机器未运行桌面端，仍可通过命令行 `tools\agent.bat`（或 `python -m petapp.agent`）上报，复用同一份 `data\agent_config.json`。
4. 仅上报匿名消息哈希、模型名、token 数与最末级项目名，绝不上传对话内容、代码、完整路径或登录凭据。

## 4. 全局快捷键（老板键）与一键备份

- **全局快捷键（Windows）**：在 **⚙ 设置 → 🔔 提醒与热键** 配置：
  - **老板键（隐藏 / 呼出）**（默认 `Alt+Shift+P`）：一键隐藏桌宠、气泡、审批卡、面板与顶部余额栏（后台同步与 hooks 保持运行）；再次按键或点击系统托盘图标即可恢复。
  - **快捷勿扰**（默认 `Alt+Shift+D`）：共享屏幕或开会时一键静音。
- **配置与皮肤一键备份**：在 **⚙ 设置 → 💾 备份与更新** 点 **📦 导出备份**，一键将设置、数据与自定义皮肤（`assets/skins/`）打包为 `.zip`（默认自动脱敏密钥），换电脑后点 **📥 导入恢复** 即可热重载生效。

## 5. 命令行遥控（`tools\pet.bat` / `python -m petapp.pet_cli`）

```bash
tools\pet.bat focus                  # 开启番茄专注计时
tools\pet.bat rest                   # 切到休息状态
tools\pet.bat done "编译过了"         # 庆祝并显示自定义气泡
tools\pet.bat say "喝口水"            # 显示自定义气泡
tools\pet.bat run pytest -q          # 跑命令并根据退出码切换庆祝/晕倒
tools\pet.bat panel settings         # 打开指定面板页（overview / settings / devices / system）
tools\pet.bat usage                  # 打印当前额度与今日统计
tools\pet.bat sessions               # 打印当前活跃 Claude / Codex 会话
tools\pet.bat widget 构建 通过 600    # 在会话页挂载一个临时自定义小组件
```

## 6. 一键体检与诊断报告

在 **⚙ 设置 → 💾 备份与更新** 点击 **🩺 一键体检**（或命令行运行 `tools\check.bat` / `python -m petapp.check`），检查素材、hooks、本地端口（`127.0.0.1:47828`）状态，并支持一键复制自动脱敏的诊断报告。
