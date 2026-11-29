# Claude Pet

**English** | [简体中文](README.zh-CN.md)

A lightweight desktop pet with real-time AI quota monitoring, approval cards, and visual skin customization — built for **Claude Code**, **Codex**, **Gemini (Antigravity)**, **DeepSeek**, and custom HTTP APIs.

---

## Highlights

- **Out-of-the-Box Original Pixel Pet**: Ships with an original 16-bit pixel character (`assets/default/`) and pixel-sharp rendering — no extra assets or Python setup required.
- **Unified Provider Bar & Quota HUD**: Track 5-hour / weekly limits and API balances side by side in a hover HUD, an auto-hiding top quota strip, and an equal-tab dashboard (`Claude`, `Codex`, `Gemini`, `DeepSeek`, custom APIs).
- **Live Session Sync & Desktop Approvals**: Reacts to thinking, coding, shell commands, errors, and completions; approve or answer Claude Code permission prompts right from the pet.
- **Visual 3×3 Skin Editor**: Switch between saved skins anytime, click any of the 9 action thumbnails in Settings to swap GIF / PNG / WebP sprites directly, or slice an AI sprite sheet in one click.
- **One-Click Self-Updater**: Right-click → **Check for Updates** to download, verify SHA-256, update in place (preserving `data/` and custom skins), and restart automatically.
- **Works Without AI Too**: Built-in Pomodoro focus timer, ambient CPU/idle awareness, system monitor rings (CPU / RAM / GPU / Disk / Network), and CLI remote control.

---

## Quick Start (Windows Portable — Recommended)

No Python installation required.

1. Download the latest `claude-pet-*-win-x64.zip` from [GitHub Releases](https://github.com/xShadowMoon/claude-pet/releases).
2. Extract to any folder and double-click **`claude-pet.exe`** (or `run.bat`).
3. *(Optional)* Connect Claude Code hooks and terminal status line by double-clicking **`install-hooks.bat`**.

> Tip: Right-click the pet → **Settings** (`⚙`) to configure themes (light / dark), skins, quota strip, reminders, and updates — all changes take effect immediately.

---

## Customize Your Pet

- **Swap any action directly**: Open **Settings (`⚙`) → Appearance & Skins**, then click any of the 9 action thumbnails to replace it with your own `.gif`, `.png`, or `.webp`.
- **Import an AI sprite sheet**: Generate a 3×3 pixel sprite sheet using the prompts in [`docs/ASSET-PROMPTS.md`](docs/ASSET-PROMPTS.md), then click **Sprite Sheet** in Settings to auto-remove the background, slice, and save as a reusable skin.

---

## Documentation

| Guide | English | 中文 |
| --- | --- | --- |
| Configuration, Hooks, Providers & CLI | [docs/CONFIGURATION.md](docs/CONFIGURATION.md) | [docs/CONFIGURATION.zh-CN.md](docs/CONFIGURATION.zh-CN.md) |
| Development, `src/` Layout & Building | [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | [docs/DEVELOPMENT.zh-CN.md](docs/DEVELOPMENT.zh-CN.md) |
| AI Pixel Sprite Prompts & Slicer | — | [docs/ASSET-PROMPTS.md](docs/ASSET-PROMPTS.md) |
| Release History | [docs/CHANGELOG.md](docs/CHANGELOG.md) | [docs/CHANGELOG.md](docs/CHANGELOG.md) |
| Contributing & Commit Convention | [CONTRIBUTING.md](CONTRIBUTING.md) | [CONTRIBUTING.md](CONTRIBUTING.md) |
| Credits & Licenses | [CREDITS.md](CREDITS.md) | [CREDITS.md](CREDITS.md) |
