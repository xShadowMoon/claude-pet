# Claude Pet

**English** | [简体中文](README.zh-CN.md)

A lightweight desktop pet (**Hanaki** & built-in pixel pets) with real-time cross-platform AI quota monitoring, desktop approval cards, frosted glass themes with adjustable opacity, unified multi-agent usage reports, community `.petpkg` skin packs, and SHA-256 verified auto-updates.

---

## Supported AI Platforms & Agents

| Platform / Agent | Live Quota / Balance | Local Usage Stats | Desktop Pet State Hooks | Setup |
| --- | :---: | :---: | :---: | --- |
| **Claude Code** | 5h / Weekly / Extra | Auto-scanned | 1-click Hook + Approval Cards | 1-click in Onboarding / Settings |
| **Codex** | 5h / Weekly | Auto-scanned | Auto-detected | Zero-config toggle |
| **Gemini (Antigravity)** | Model quotas | — | Auto-detected | Local auto-read / Google OAuth |
| **Gemini CLI** | — | Auto-scanned (`~/.gemini`) | 1-click Hook | 1-click in `🔌 Agent` / Onboarding |
| **GitHub Copilot** | Premium Requests % | — | — | Zero-config (`apps.json`/`gh`) or Token |
| **Cursor** | — | — | 1-click Hook (`~/.cursor/hooks.json`) | 1-click in `🔌 Agent` / Onboarding |
| **OpenCode** | — | Auto-scanned (`opencode.db`) | Webhook / CLI | Zero-config background scan |
| **Cline / Roo Code** | — | Auto-scanned (`taskHistory.json`) | Webhook / CLI | Zero-config background scan |
| **DeepSeek** | Live CNY/USD balance | — | — | Paste API key + low-balance alert |
| **Custom HTTP APIs & Agents** | OpenRouter / SiliconFlow / Kimi / Zhipu / MiniMax / NewAPI | Webhook usage log | `POST /agent/event` + `claude-pet-cli` | Presets & copyable snippets |

---

## Highlights (v0.8.5)

- **3-Step Guided Onboarding**: Live theme & skin preview, automatic detection of local Claude Code / Codex / Gemini / Copilot / Cursor / OpenCode, and instant desktop mode selection (`Pet + Top Strip` / `Pet Only` / `Strip Only`).
- **4 Themes + Live Glass Opacity Slider**: Switch freely between **Light Pink (`☀`)**, **Dark Pink (`☾`)**, **Frosted Glass Dark (`◈`)**, and **Frosted Glass Light (`◇`)**, with a real-time **25%–85% opacity slider** synced across all floating windows and native Windows Acrylic blur.
- **Unified Multi-Platform Dashboard & Share Cards**: Per-platform expandable cards, 371-day activity heatmap, stacked trends, daily spending alerts, plus 1-click **CSV / JSON export** and themed **PNG usage share cards** (saved & copied to clipboard).
- **Visual 3×3 Skin Editor & `.petpkg` Skin Packs**: Ships with 3 original 16-bit pixel pets (**Hanaki**, **Pixel Cat**, **Cyber Bot**). Swap individual poses, slice AI sprite sheets, or export/import shareable `.petpkg` / `.zip` skin packs via drag-and-drop.
- **Personality Dialogue Packs, Custom Sounds & Quiet Hours**: Switch between **Default (Hanaki)**, **Tsundere**, **Minimal**, or import your own JSON dialogue pack; customize `.wav` chimes and schedule overnight **Quiet Hours** (e.g. `23:00–08:00`).
- **Meeting-Ready Controls, Redacted Backup & Safe Auto-Update**: Tray quick toggles & Windows global hotkeys for **Boss Key (`Alt+Shift+P`)**, **Quick DND (`Alt+Shift+D`)**, **Pet-Only Hide (keep Quota Strip)**, and **Cycle Theme**; 1-click redacted backup/diagnostics and SHA-256 verified updates with automatic rollback protection.

---

## Quick Start

### Windows (No Python Required)
Download from [GitHub Releases](https://github.com/xShadowMoon/claude-pet/releases):
1. **One-Click Installer (Recommended)**: Run `claude-pet-*-win-x64-setup.exe` (no admin/UAC required).
2. **Portable ZIP**: Extract `claude-pet-*-win-x64.zip` and double-click **`claude-pet.exe`**.

### macOS / Linux (From Source)
```bash
git clone https://github.com/xShadowMoon/claude-pet.git
cd claude-pet
pip install -e .
claude-pet
```
*(An on-demand macOS `.app` build workflow is also included in [`.github/workflows/build-macos.yml`](.github/workflows/build-macos.yml).)*

---

## Documentation

| Guide | English | 中文 |
| --- | --- | --- |
| Configuration, Hooks, Providers, Sync & Hotkeys | [docs/CONFIGURATION.md](docs/CONFIGURATION.md) | [docs/CONFIGURATION.zh-CN.md](docs/CONFIGURATION.zh-CN.md) |
| Development, `src/` Layout & Building | [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | [docs/DEVELOPMENT.zh-CN.md](docs/DEVELOPMENT.zh-CN.md) |
| AI Pixel Sprite Prompts & Slicer | — | [docs/ASSET-PROMPTS.md](docs/ASSET-PROMPTS.md) |
| Release History | [docs/CHANGELOG.md](docs/CHANGELOG.md) | [docs/CHANGELOG.md](docs/CHANGELOG.md) |
| Contributing & Commit Convention | [CONTRIBUTING.md](CONTRIBUTING.md) | [CONTRIBUTING.md](CONTRIBUTING.md) |
| Credits & Licenses | [CREDITS.md](CREDITS.md) | [CREDITS.md](CREDITS.md) |
