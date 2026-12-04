# Claude Pet 桌面宠物

[English](README.md) | **简体中文**

一只轻量级桌面宠物（内置原创像素角色 **Hanaki** 等 3 套皮肤），集成多平台 AI 实时额度监控、磨砂液态玻璃主题、分平台统一统计与账单卡片分享、桌宠审批卡片、社区皮肤包分享以及 SHA-256 校验安全自更新。

---

## 支持的 AI 平台与 Agent 一览

| 平台 / Agent | 实时额度 / 余额 | 本地用量统计 | 桌宠动作联动 | 接入方式 |
| --- | :---: | :---: | :---: | --- |
| **Claude Code** | 5h / 本周 / 额外额度 | 自动扫描 | 一键 Hook + 桌宠审批卡 | 新手引导 / 设置一键连接 |
| **Codex** | 5h / 本周额度 | 自动扫描 | 自动感知 | 零配置勾选启用 |
| **Gemini (Antigravity)** | 模型额度 | — | 自动感知 | 本机自动读取 / Google 登录 |
| **Gemini CLI** | — | 自动扫描（`~/.gemini`） | 一键 Hook | 新手引导 / `🔌 自助接入` 一键写入 |
| **GitHub Copilot** | 高级请求剩余 % | — | — | 零配置读取本机登录或粘贴 Token |
| **Cursor** | — | — | 一键 Hook（`~/.cursor/hooks.json`） | 新手引导 / `🔌 自助接入` 一键写入 |
| **OpenCode** | — | 自动扫描（`opencode.db`） | Webhook / CLI | 后台零配置自动汇总 |
| **Cline / Roo Code** | — | 自动扫描（`taskHistory.json`） | Webhook / CLI | 后台零配置自动汇总 |
| **DeepSeek** | 实时余额 + 低额提醒 | — | — | 粘贴 API Key |
| **自定义接口 & 任意 Agent** | OpenRouter / 硅基流动 / Kimi / 智谱 / MiniMax / 中转站 | Webhook 记账 | `POST /agent/event` + CLI | 内置预设与自助复制模板 |

---

## 核心亮点（v0.8.5）

- **3 步新手引导向导**：启动即可实时预览 4 套主题与角色，自动检测本机 Claude Code / Codex / Gemini / Copilot / Cursor / OpenCode 并一键接入，自由选择「桌宠 + 灵动岛 / 仅桌宠 / 仅灵动岛」形态。
- **4 套主题 + 玻璃不透明度实时滑块**：支持 **☀ 浅粉**、**☾ 暗夜粉**、**◈ 玻璃深**、**◇ 玻璃浅** 四套风格，玻璃模式下提供 **25%–85% 实时不透明度滑块**，联动主面板、顶部灵动岛、审批卡片、HUD 与 Windows 原生 Acrylic 磨砂层。
- **分平台统一统计 & 一键导出/分享卡片**：每个平台独立整合卡片（实时额度 + 周期统计 + 模型/会话展开）、371 天活跃热力图、每日堆叠趋势、每日花费预警，以及一键导出 **CSV / JSON** 与高颜值 **PNG 账单分享卡片**（自动复制剪贴板）。
- **可视化 3×3 换皮 & `.petpkg` 皮肤包分享**：内置 3 套原创 16-bit 像素皮肤（**Hanaki** / **像素橘猫** / **赛博小机**），支持点图单槽替换、AI 精灵表一键抠底切图，以及 `.petpkg` / `.zip` 皮肤包一键导出与拖放导入。
- **台词性格包、自定义提示音 & 定时静音时段**：内置 **默认元气 (Hanaki)** / **傲娇模式** / **极简播报** 并支持导入导出自定义 JSON 台词包；支持替换本地 `.wav` 完成/等待提示音，以及跨午夜定时静音时段（如 `23:00–08:00`）。
- **开会防社死控制、一键脱敏诊断 & 安全回滚更新**：托盘菜单与 Windows 全局快捷键支持 **老板键（`Alt+Shift+P`）**、**快捷勿扰（`Alt+Shift+D`）**、**仅藏桌宠保留灵动岛**、**快速切主题**；一键脱敏备份/诊断报告，以及 SHA-256 校验 + 失败自动回滚的就地自更新。

---

## 快速上手

### Windows（免 Python，两种方式任选）
前往 [GitHub Releases](https://github.com/xShadowMoon/claude-pet/releases) 下载最新版：
1. **一键安装版（推荐）**：下载 `claude-pet-*-win-x64-setup.exe`，下一步 → 完成（**无需管理员权限**）。
2. **便携免安装版**：下载 `claude-pet-*-win-x64.zip`，解压后直接双击 **`claude-pet.exe`**。

### macOS / Linux（源码运行）
```bash
git clone https://github.com/xShadowMoon/claude-pet.git
cd claude-pet
pip install -e .
claude-pet
```
*（仓库同时提供按需触发的 macOS 打包工作流 [`.github/workflows/build-macos.yml`](.github/workflows/build-macos.yml)。）*

---

## 进阶文档

| 文档内容 | 中文 | English |
| --- | --- | --- |
| 配置、Hooks、额度来源、多设备同步、热键与备份 | [docs/CONFIGURATION.zh-CN.md](docs/CONFIGURATION.zh-CN.md) | [docs/CONFIGURATION.md](docs/CONFIGURATION.md) |
| 源码运行、`src/` 目录结构、测试与打包构建 | [docs/DEVELOPMENT.zh-CN.md](docs/DEVELOPMENT.zh-CN.md) | [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) |
| AI 像素精灵表提示词与切图指南 | [docs/ASSET-PROMPTS.md](docs/ASSET-PROMPTS.md) | — |
| 版本更新记录 | [docs/CHANGELOG.md](docs/CHANGELOG.md) | [docs/CHANGELOG.md](docs/CHANGELOG.md) |
| 贡献规范与 Conventional Commits | [CONTRIBUTING.md](CONTRIBUTING.md) | [CONTRIBUTING.md](CONTRIBUTING.md) |
| 素材署名与许可说明 | [CREDITS.md](CREDITS.md) | [CREDITS.md](CREDITS.md) |
