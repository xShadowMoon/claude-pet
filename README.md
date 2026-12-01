# Claude Pet

**English** | [简体中文](README.zh-CN.md)

A lightweight desktop pet with real-time AI quota monitoring, desktop approval cards, visual skin customization, and 1-click multi-device sync — built for **Claude Code**, **Codex**, **Gemini (Antigravity)**, **DeepSeek**, and custom HTTP APIs.

---

## Highlights

- **Zero-Setup Onboarding & 3 Built-In Pixel Skins**: Ships with 3 original 16-bit pixel characters (default anime pet, pixel orange cat, and cyber bot) plus a first-launch welcome card that auto-detects Claude Code, Codex, and Antigravity and connects hooks in one click.
- **Compact Card ↔ Wide Workspace**: Switch between a sleek compact card (`412×640`) next to the pet and a spacious wide control window (`~1120×720`, resizable up to `1600×900`) with a 2-column AI overview dashboard and an organized 6-section Settings workspace.
- **Reorderable Top Quota Strip & All-in-One Overview (`❖`)**: Track 5-hour / weekly limits and API balances side by side in a hover HUD, an auto-hiding top quota strip (freely reorderable via right-click or Settings), and an overview grid with 7-day usage summaries.
- **Accurate Live Session Reactions & Approvals**: Smoothly switches between thinking, coding, shell execution, reading, waiting for approval (with interactive desktop allow/deny cards), completion, and idle — with live action previews in Settings.
- **In-App Multi-Device Sync (No `.bat` Needed)**: Copy a 1-click pairing code on your primary PC and paste it on another machine inside **⇄ Multi-Device Sync** to auto-fill address and secret, test connectivity, and sync anonymized stats over LAN or Tailscale.
- **Visual 3×3 Skin Editor & Drag-and-Drop**: Click any of the 9 action thumbnails in Settings to replace GIF / PNG / WebP sprites, drag and drop a sprite sheet / GIF / skin folder directly onto the pet or Settings, or slice an AI sprite sheet in one click.
- **Boss Key, 1-Click Backup & Auto-Updater**: Global Windows Boss Key (`Alt+Shift+P`) and quick DND hotkey (`Alt+Shift+D`), 1-click redacted `.zip` backup/restore of settings and skins, and daily silent update checks with SHA-256 verified in-place upgrades.

---

## Quick Start (Windows — No Python Required)

Choose either release package from [GitHub Releases](https://github.com/xShadowMoon/claude-pet/releases):

1. **One-Click Installer (Recommended)**: Download `claude-pet-*-win-x64-setup.exe`, click Next → Finish (no admin/UAC required), and launch from the desktop shortcut.
2. **Portable ZIP**: Download `claude-pet-*-win-x64.zip`, extract anywhere, and double-click **`claude-pet.exe`**.
3. On first launch, check the detected tools on the Welcome card and click **Start** — Claude Code hooks connect automatically inside the app.

> Tip: Click **`⤢`** in the panel header anytime to toggle between **Compact Card** and **Wide Window** mode. Open **Settings (`⚙`)** to browse all 6 cleanly separated sections (Appearance, Behavior & Actions, Top Quota Strip, AI & Approvals, Alerts & Hotkeys, Backup & Updates).

---

## Customize Your Pet

- **Switch preset skins**: Open **Settings (`⚙`) → Appearance & Skins** to switch between the 3 built-in pixel pets or your own saved skins.
- **Drag & drop or click to swap**: Drag any sprite sheet, `.gif`, or skin folder directly onto the pet or Settings page, or click any thumbnail in the 3×3 action grid to replace a single pose.
- **Generate an AI sprite sheet**: Use the prompts in [`docs/ASSET-PROMPTS.md`](docs/ASSET-PROMPTS.md) and click **Sprite Sheet** in Settings to auto-remove the background, slice, and save as a reusable skin.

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
