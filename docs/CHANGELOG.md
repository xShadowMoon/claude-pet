# Changelog

All notable changes to Claude Pet are documented in this file.

## v0.8.5 (2026-12-03)
- **feat(onboarding)**: Upgraded `WelcomeDialog` into a 3-step guided wizard (**Appearance & Skin** → **Auto-Detect Local AI Tools** including Claude Code, Codex, Gemini/AG, Gemini CLI, GitHub Copilot, Cursor, OpenCode → **Desktop Mode** `Pet + Strip` / `Pet Only` / `Strip Only`).
- **feat(reports)**: Added `src/petapp/reports.py` and an export toolbar on the Unified Stats page for 1-click **CSV** (UTF-8-SIG Excel-friendly), **JSON**, and themed **PNG usage share cards** (saved & copied straight to clipboard).
- **feat(skins)**: Added community `.petpkg` / `.zip` skin package export & safe import (`export_skin_package`, `import_skin_package`) with zip-slip validation and drag-and-drop support onto the pet or Settings page.
- **feat(dialogue-sound)**: Added `src/petapp/dialogue.py` with 3 built-in dialogue personality packs (**默认元气 Hanaki**, **傲娇模式**, **极简播报**) + custom JSON pack import/template export, custom `.wav` done/waiting chimes, and overnight **Quiet Hours** scheduling.
- **feat(controls)**: Added tray & global hotkey controls for **Pet-Only Hide (keep Quota Strip)** and **Quick Cycle Theme**, plus 1-click **Copy Diagnostic Info** in Settings with expanded multi-agent diagnostics.
- **feat(updater)**: Hardened `updater.py` with strict `.sha256` validation & corrupted archive cleanup plus automatic PowerShell rollback backup (`$Rollback`) if an in-place upgrade fails mid-copy.
- **docs(ci)**: Refreshed bilingual `README.md` / `README.zh-CN.md` with a complete multi-agent support matrix and added an on-demand macOS `.app` build workflow (`.github/workflows/build-macos.yml`).

## v0.7.8 (2026-12-03)
- **feat(agents)**: Added zero-config **GitHub Copilot** live quota provider (`src/petapp/providers/copilot.py`), background local scanners for **OpenCode** (`opencode.db` + JSON fallback) and **Cline / Roo Code** (`taskHistory.json`), and 1-click **Cursor** hook installation (`~/.cursor/hooks.json`).
- **feat(glass)**: Added a real-time **Glass Opacity** slider (`25%–85%`, default `52%`) synced across all windows and native Windows Acrylic blur, plus fixed Qt 6 stylesheet caching on hidden `ApprovalCard` frames.

## v0.7.7 (2026-12-03)
- **fix(actions)**: Added an anti-flicker animation dwell guard (`WORK_STATE_MIN_HOLD_S = 2.8s`) to stop rapid pose flickering during back-to-back tool calls while keeping instant preemption for `waiting`, `done`, `failed`, `idle`, and manual poses.

## v0.7.6 (2026-12-03)
- **fix(glass)**: Delivered true translucent frosted glass across `UsagePanel`, `QuotaStrip`, `ApprovalCard`, `QuotaHud`, `Bubble`, and context menus (eliminating drop-shadow bleed behind glass cards).

## v0.7.5 (2026-12-03)
- **feat(ui)**: Introduced the **Dark Pink (`☾ 暗夜粉`)** theme, renamed the built-in default pixel character to **Hanaki**, redesigned the Unified Stats page into per-platform expandable `PlatformSectionCard` blocks, added Gemini CLI scanner + 1-click hooks, universal `POST /agent/event` self-service connector, Zhipu/MiniMax presets, and daily spending alerts.

## v0.6.0 (2026-11-30)
- **feat(ui)**: Added 1-click **Compact Card ↔ Wide Window** toggle (`⤢` / `⤡`) in `UsagePanel` with independent remembered geometry (wide mode defaults to ~1120×720, resizable up to 1600×900, never fullscreen) and a responsive 2-column `OverviewPage` with a 7-day usage summary.
- **feat(settings)**: Reorganized `SettingsPage` into 6 cleanly separated sections (**外观与皮肤**, **行为与动作**, **顶部余额栏**, **AI 与审批**, **提醒与热键**, **备份与更新**) with a pinned left navigation sidebar in wide mode, compact 2×3 top pills in compact mode, and a live action status & 1-click pose preview bar.
- **fix(actions)**: Fixed pet action switching during active AI work — `PostToolUse` now transitions back to `thinking` (or `agent` if subagents remain), `SessionEnd` resets `base_state` to `idle`, Codex `interrupt` / session removal resets immediately instead of lingering for 150s, permission approval restores the real tool action kind (`running`/`working`/`reading`), and quiet transitions sync immediately without waiting for `_sweep`.
- **feat(hotkeys)**: Added zero-dependency Windows global hotkeys (`src/petapp/hotkeys.py`) for **Boss Key** hide/restore (`Alt+Shift+P`) and **Quick DND** (`Alt+Shift+D`) with tray-click restore and conflict detection.
- **feat(backup)**: Added pure-Python 1-click `.zip` backup & restore (`src/petapp/backup.py`) for settings, data files, and custom skins (`assets/skins/`) with default secret redaction and zip-slip protection.
- **feat(providers)**: Added a generic OpenAI-compatible relay (`credit_grants`) preset to custom providers, and updated bilingual README & Configuration documentation.

## v0.5.1 (2026-11-30)
- **feat(sync)**: Built multi-device sync client (`AgentWorker`) directly into the desktop pet UI (**⇄ 多设备同步** page + quick **⇄ 同步** shortcut in Settings) — no `tools\agent.bat` or manual `agent_config.json` editing required. Supports 1-click pairing code copy/auto-split, live connection test, immediate push, and instant address editing.
- **fix(sync)**: Filtered out unusable `169.254.x.x` link-local virtual adapter IPs from `sync_hub.local_addresses()` and prioritized Tailscale / `192.168.x.x` LAN addresses.
- **fix(ui)**: Scoped `QScrollArea` viewport transparent stylesheet to `QWidget#qt_scrollarea_viewport` so `#primary` rose buttons keep full contrast in Light mode.

## v0.5.0 (2026-11-30)
- **feat(strip)**: Made the top quota bar freely reorderable — fixed `QuotaStrip.move_provider()` skipping disabled providers, added direct cell right-click move/pin-first actions, and added a visual `↑/↓` & visibility order editor in Settings (`⚡ 常用设置`).
- **feat(packaging)**: Added a zero-admin Windows One-Click Installer (`packaging/claude-pet.iss`, Inno Setup 6) built alongside the portable ZIP in `release.yml` (creates desktop/start menu shortcuts and clean uninstaller automatically).
- **feat(ui)**: Added an all-in-one **Overview** page (`❖ 总览`) summarizing all enabled AI quotas/balances in the user's strip order with click-to-open cards, plus friendly empty-state action cards in `QuotaPage`.
- **feat(skins)**: Bundled 2 additional original 16-bit pixel preset skins under `assets/presets/` (**像素橘猫** `preset/cat` and **赛博小机** `preset/bot`) and enabled drag-and-drop import of sprite sheets, GIFs, or skin folders onto the pet or Settings page.
- **feat(diagnostics)**: Added a 1-click **Copy Diagnostic Info** button in the GUI self-check dialog with automatic secret/API-key redaction.

## v0.4.8 (2026-11-30)
- **feat(onboarding)**: Added first-launch local AI auto-discovery (`~/.claude`, `~/.codex`, Antigravity) and a 1-screen themed Welcome card (`src/petapp/onboarding.py`) with 1-click in-app Claude Code connection (no `.bat` scripts required).
- **feat(settings)**: Simplified Settings (`⚙`) into beginner-first top-level cards (3×3 visual skin editor, 6 everyday switches, 1-click Claude Code connect/disconnect & GUI self-check, version & update) while folding power-user knobs into a collapsed `🔧 高级选项` drawer.
- **feat(updater)**: Added silent daily background update checks (once per 24h) with a subtle `⚙•` badge and one-time gentle bubble when a newer release is available, plus `tools/` mirroring in `apply_update.ps1`.
- **feat(packaging)**: Embedded a custom multi-size pixel `app.ico` into `claude-pet.exe` and `claude-pet-cli.exe`, and moved helper `.bat`/`.cmd` scripts into `tools/` inside the portable ZIP for a clean root directory.
- **fix(ui)**: Fixed horizontal text cutoff on the Settings page after switching light/dark theme via `_FitScrollArea` width clamping and horizontal `QSizePolicy.Ignored` on skin controls.
- **fix(assets)**: Regenerated `assets/default/06_idle.gif` blink frame 3 directly on the base sprite grid so the character no longer jumps in scale when blinking.

## v0.4.7 (2026-11-29)
- **fix(updater)**: Replaced detached `cmd.exe` updater (`timeout` failure without console) with a UTF-8 BOM PowerShell self-updater (`apply_update.ps1`) that reliably waits for process exit, verifies `claude-pet.exe` & `_internal\python312.dll` unlock before copying, logs to `data\updates\update.log`, and cleanly restarts.
- **fix(tray)**: Hide system tray icon cleanly on `quit_app()` to prevent ghost tray icons on Windows restart.
- **ci(release)**: Added a live frozen `claude-pet.exe` startup smoke test to `release.yml` before publishing releases.

## v0.4.6 (2026-11-29)
- **feat(ui)**: Replaced cramped `◈` button with an equal dynamic provider icon bar (`Claude`, `Codex`, `Gemini`, `DeepSeek`, custom APIs, plus `＋` manage button); clicking any provider opens its dedicated view directly.
- **feat(skins)**: Added an inline 3×3 visual action-slot grid in Settings (`⚙`) so users can click any action image directly to swap GIF / PNG / WebP files and rename skins inline.
- **feat(providers)**: Prioritized non-zero DeepSeek currencies (hiding `$0.00` when another currency has balance) and removed raw English quota descriptions from Antigravity/Gemini cards.
- **fix(behavior)**: Mapped `web` and `bye` away from the napping sprite (`04_smile.gif`) and restricted random wandering/walk animation strictly to `idle` state.
- **feat(bubble)**: Dynamic 5s–14s reading duration with cursor hover-to-pause (while preserving click-through), stripped shell prefixes & markdown noise from tool/reply summaries.

## v0.4.5 (2026-11-29)
- **feat(ui)**: Visual 2-column System dashboard with `RingGauge` and `MiniSparkline`, compact icon top bar, opaque dark-mode card, and auto-hidden disabled Codex tab.
- **fix(updater)**: Fixed `make_url_opener()` callable invocation in `updater.py`.

## v0.4.4 (2026-11-29)
- **feat(skins)**: Multi-skin manager (`assets/skins/<name>/`, built-in `default`, legacy root fallback) with instant switching.
- **feat(settings)**: Unified scrollable Settings page (`⚙`) and slim right-click menu.
- **feat(updater)**: One-click in-app self-updater preserving `data/` and custom skins.
- **feat(strip)**: Automatically hide disabled providers from the top quota strip.

## v0.4.3 (2026-11-29)
- **feat(assets)**: Bundled original 16-bit pixel default pet (`assets/default/`), AI prompt guide (`docs/ASSET-PROMPTS.md`), zero-dependency sprite sheet slicer (`sprite_slicer.py`), and pixel-sharp rendering mode.

## v0.4.2 (2026-11-29)
- **feat(providers)**: Antigravity / Gemini dual-channel quota provider (local RPC + Google OAuth PKCE), global proxy, universal quota alerts, custom POST presets, light/dark themes, auto-hiding strip, and Windows portable ZIP releases.

## v4.1 / v4.0 / v3.x
- Top quota strip, pluggable provider architecture, DeepSeek balance, custom HTTP APIs, multi-device LAN/Tailscale sync hub & agent, Codex dual-assistant support, hover quota HUD, and Claude Code hooks/approval cards.
