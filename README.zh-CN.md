# Claude Pet 桌面宠物

[English](README.md) | **简体中文**

一只轻量级桌面宠物，集成多平台 AI 额度监控、桌宠审批卡片、可视化换皮与一键更新，支持 **Claude Code**、**Codex**、**Gemini (Antigravity)**、**DeepSeek** 及任意自定义接口。

---

## 核心亮点

- **开箱即用原创像素角色**：内置原创 16-bit 像素风默认桌宠（`assets/default/`）与像素锐利渲染，解压即可直接运行，无需安装 Python。
- **平级多来源额度面板 & 悬浮条**：统一查看 Claude、Codex、Gemini、DeepSeek 及自定义接口的 5 小时 / 本周限额与余额，支持悬停头顶血条、屏幕顶部贴边自动收起额度条与低额/回满提醒。
- **会话实时联动 & 桌宠点允许**：自动跟随思考、写代码、跑命令、报错、完成等状态，气泡按字数停留 5~14 秒并支持鼠标悬停暂停消失；Claude Code 权限弹窗可直接在桌宠上批准。
- **设置页 3×3 直接点图换皮**：支持保存多套皮肤随时切换；在设置页直接点击 9 个动作缩略图即可替换任意 GIF / PNG / WebP，也支持 AI 精灵表一键抠底切图。
- **右键一键更新**：右键桌宠 → **检查更新**，自动下载校验 SHA-256、安全替换程序文件并自动重启（自动保留 `data\` 与自定义皮肤）。
- **无 AI 也能玩**：内置番茄专注计时、电脑硬件环形仪表盘（CPU / 内存 / 显卡 / 磁盘 / 网速）、本地久坐提醒与命令行遥控。

---

## 快速上手（Windows 免安装便携版，推荐）

无需安装 Python，2 步即可运行：

1. 前往 [GitHub Releases](https://github.com/xShadowMoon/claude-pet/releases) 下载最新的 `claude-pet-*-win-x64.zip` 并解压到任意文件夹。
2. 直接双击 **`claude-pet.exe`**（或 `run.bat`），桌宠就会出现在屏幕右下角。
3. *（可选）* 如需联动 Claude Code：双击 **`install-hooks.bat`** 自动配置 hooks 与终端状态栏。

> 提示：右键桌宠 → **设置…**（或点面板右上角 `⚙`）即可一站式调整皮肤、浅粉/暗夜主题、顶部额度条、行为提醒与检查更新，所有改动即时生效。

---

## 自定义角色皮肤

- **直接点图换动作**：打开 **⚙ 设置 → 🎨 外观与皮肤**，点击 3×3 九宫格中的任意动作图片，直接选择你的 `.gif` / `.png` / `.webp` 替换，并可随时改名保存为独立皮肤。
- **AI 精灵表一键切图**：参考 [`docs/ASSET-PROMPTS.md`](docs/ASSET-PROMPTS.md) 复制通用像素风提示词生成 3×3 精灵表，在设置页点 **✨ 精灵表** 自动抠底切帧并保存。

---

## 进阶文档

| 文档内容 | 中文 | English |
| --- | --- | --- |
| 配置、Hooks、额度来源、多设备同步与命令行 | [docs/CONFIGURATION.zh-CN.md](docs/CONFIGURATION.zh-CN.md) | [docs/CONFIGURATION.md](docs/CONFIGURATION.md) |
| 源码运行、`src/` 目录结构、测试与打包构建 | [docs/DEVELOPMENT.zh-CN.md](docs/DEVELOPMENT.zh-CN.md) | [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) |
| AI 像素精灵表提示词与切图指南 | [docs/ASSET-PROMPTS.md](docs/ASSET-PROMPTS.md) | — |
| 版本更新记录 | [docs/CHANGELOG.md](docs/CHANGELOG.md) | [docs/CHANGELOG.md](docs/CHANGELOG.md) |
| 贡献规范与 Conventional Commits | [CONTRIBUTING.md](CONTRIBUTING.md) | [CONTRIBUTING.md](CONTRIBUTING.md) |
| 素材署名与许可说明 | [CREDITS.md](CREDITS.md) | [CREDITS.md](CREDITS.md) |
