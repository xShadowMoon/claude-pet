# Claude Pet 桌面宠物

[English](README.md) | **简体中文**

一只轻量级桌面宠物，集成多平台 AI 额度监控、桌宠审批卡片、可视化换皮、应用内多设备同步与一键更新，支持 **Claude Code**、**Codex**、**Gemini (Antigravity)**、**DeepSeek** 及任意自定义接口。

---

## 核心亮点

- **小白零门槛上手 + 3 套原创像素皮肤**：内置 3 套原创 16-bit 像素角色（白毛少女 / 像素橘猫 / 赛博小机）；首次启动自动弹出引导卡，识别本机 Claude Code / Codex / Antigravity 并在应用内一键连接，无需翻找 `.bat`。
- **小卡片 ↔ 大窗口自由切换 & 6 大分组设置**：点面板顶栏 **`⤢`** 可在紧凑小卡片与宽屏大窗口（默认约 `1120×720`，可拖放调整至 `1600×900`，不占全屏）间一键切换；设置页拆分为 **外观与皮肤 / 行为与动作 / 顶部余额栏 / AI 与审批 / 提醒与热键 / 备份与更新** 6 个清晰分区。
- **可自由排序的顶部余额栏 & 一屏总览（`❖`）**：统一查看所有 AI 平台的 5 小时 / 本周限额与 API 余额；顶部栏支持单元格右键或设置页 `↑/↓` 自由调整顺序与显隐，总览页在宽屏下自动双列排布并展示近 7 天用量摘要。
- **精准会话动作联动 & 桌宠点允许**：自动跟随思考、写代码、跑命令、看代码、等确认、报错与完成状态，工具结束后即时回到思考、会话结束/中断即时回到待机；支持在设置页随时试看所有动作。
- **应用内一键多设备同步（告别 `agent.bat`）**：主电脑在 **⇄ 多设备同步** 点 **📋 复制配对码**，副电脑直接粘贴进地址框自动拆分填入地址和密钥，支持一键测试连通与随时改地址。
- **3×3 点图换皮 & 拖放即换**：点击设置页 9 宫格缩略图直接替换任意 GIF / PNG / WebP，或直接把精灵表 / GIF / 文件夹拖到桌宠或设置窗口即可导入。
- **老板键、一键备份 & 自动更新**：Windows 全局老板键（默认 `Alt+Shift+P` 一键隐藏/呼出）与快捷勿扰（`Alt+Shift+D`）、配置与自定义皮肤一键 `.zip` 脱敏备份/恢复，以及每日静默检查更新与 SHA-256 校验就地升级。

---

## 快速上手（Windows 免 Python，两种下载任选）

前往 [GitHub Releases](https://github.com/xShadowMoon/claude-pet/releases) 下载最新版：

1. **一键安装版（推荐小白）**：下载 `claude-pet-*-win-x64-setup.exe`，双击「下一步 → 完成」自动创建桌面快捷方式并启动（**无需管理员权限**）。
2. **便携免安装版**：下载 `claude-pet-*-win-x64.zip`，解压到任意文件夹后双击 **`claude-pet.exe`**。
3. 首次启动在欢迎引导卡勾选本机已安装的 AI 工具，点 **「✨ 开始使用」** 即可应用内一键连接 Claude Code。

> 提示：点击面板右上角 **`⤢`** 可随时切换 **大窗口 / 小卡片**；旧版用户可直接在 **⚙ 设置 → 💾 备份与更新 → ⬆ 检查更新** 一键升级（自动保留 `data\` 与自定义皮肤）。

---

## 自定义角色皮肤

- **切换内置预设**：打开 **⚙ 设置 → 🎨 外观与皮肤**，一键切换 3 套内置像素皮肤或你保存的自定义皮肤。
- **直接点图或拖放换皮**：点击 3×3 九宫格任意动作图片选择 `.gif` / `.png` / `.webp` 替换，或直接把图片/精灵表/文件夹拖到桌宠上。
- **AI 精灵表一键切图**：参考 [`docs/ASSET-PROMPTS.md`](docs/ASSET-PROMPTS.md) 复制像素风提示词生成 3×3 精灵表，点 **✨ 切精灵表** 自动抠底切帧并保存。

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
