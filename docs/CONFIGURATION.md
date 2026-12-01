# Configuration & Integrations

**English** | [简体中文](CONFIGURATION.zh-CN.md)

## 1. Connecting Claude Code (In-App 1-Click or CLI)

Open **Settings (`⚙`) → AI & Approvals** (or the first-launch Welcome card) and click **Connect Claude Code** — no `.bat` scripts needed. You can also run `tools\install-hooks.bat` (portable/installed) or `python -m petapp.install_hooks` from source. It backs up `~/.claude/settings.json` before writing:

- **15 async lifecycle hooks**: session start/end, prompts, tool calls/failures, notifications, subagents, compaction, turn completion, and tasks. All run asynchronously and always exit `0` when the pet is closed.
- **Permission approval hook** (`PermissionRequest`): shows an interactive approval card above the pet.
- **Terminal status line**: displays model, context %, 5-hour / weekly quota, and forwards official quota data to the pet (leaves any existing custom status line untouched).

### Useful CLI Options

```bash
python -m petapp.install_hooks --project        # Install only for current project's .claude/settings.json
python -m petapp.install_hooks --port 50000     # Use a custom local event port
python -m petapp.install_hooks --no-approve     # Skip approval cards
python -m petapp.install_hooks --no-statusline  # Skip terminal status line
python -m petapp.install_hooks --show           # Preview JSON without modifying files
python -m petapp.install_hooks --remove         # Remove only entries added by Claude Pet
```

## 2. Quota Providers, Top Strip Order & Proxy

Click **`＋`** in the panel's provider bar to enable or configure additional providers:

- **Codex**: Enable/disable in **Settings (`⚙`) → AI & Approvals**. Reads local `~/.codex/sessions` and queries `account/rateLimits/read` automatically without extra API keys. Disabled Codex is hidden from both the panel bar and top strip.
- **Gemini (Antigravity)**: Zero-config local RPC discovery when `agy` CLI or Antigravity desktop is running, with optional Google OAuth PKCE login fallback.
- **DeepSeek**: Paste your API key (stored in Windows Credential Manager, never logged or displayed in plain text). Automatically prioritizes currencies with non-zero balance and hides `$0.00` balances.
- **Custom HTTP APIs**: Built-in presets for **OpenRouter**, **NewAPI / OneAPI**, **SiliconFlow**, **Moonshot / Kimi**, and **Generic OpenAI Relay (`credit_grants`)**. Supports `GET` / `POST`, custom headers, JSON dot-path extraction, reset timestamp paths, and live connection testing.
- **Top Quota Strip Reordering**: Open **Settings (`⚙`) → Top Quota Strip** to toggle visibility and click `↑` / `↓` to reorder providers, or right-click any cell on the top bar directly.
- **Global Proxy & Alerts**: Configure an HTTP/SOCKS proxy for external quota APIs (never affects local loopback RPC or LAN sync), low-quota alert thresholds, and 100% refill notifications.

## 3. In-App Multi-Device Usage Sync

1. On your **primary PC**, open **⇄ Multi-Device Sync** in the panel, enable **Primary PC Receiver**, and click **Copy Pairing Code** (`http://<LAN-or-Tailscale-IP>:47900 | <secret>`). Link-local `169.254.x.x` virtual NICs are filtered out automatically.
2. On your **secondary PC**, open **⇄ Multi-Device Sync**, paste the pairing code into the address box (auto-splits address and secret), click **Test**, and click **Save & Sync**. You can edit the address or stop syncing anytime right inside the UI.
3. For headless machines without the desktop pet, `tools\agent.bat` (or `python -m petapp.agent`) remains supported and shares the same `data/agent_config.json`.
4. Only anonymous per-message hashes, token counts, model names, and leaf project names are synced — never conversation text, code, file paths, or credentials.

## 4. Global Hotkeys (Boss Key) & 1-Click Backup

- **Global Hotkeys (Windows)**: Configure under **Settings (`⚙`) → Alerts & Hotkeys**:
  - **Boss Key** (default `Alt+Shift+P`): instantly hides or restores the pet, bubble, approval card, panel, and top quota strip while keeping background sync and hooks running. Clicking the tray icon also restores the pet.
  - **Quick DND** (default `Alt+Shift+D`): toggles Do-Not-Disturb silence during screen sharing or meetings.
- **1-Click Backup & Restore**: Under **Settings (`⚙`) → Backup & Updates**, export all settings, data files, and custom skins (`assets/skins/`) into a single `.zip` (secrets redacted by default) and restore on any machine with one click.

## 5. CLI Remote Control (`tools\pet.bat` / `python -m petapp.pet_cli`)

```bash
tools\pet.bat focus                  # Start a Pomodoro focus session
tools\pet.bat rest                   # Switch to resting pose
tools\pet.bat done "Build passed"    # Play celebration with custom bubble text
tools\pet.bat say "Hello!"           # Show a custom speech bubble
tools\pet.bat run pytest -q          # Run a command and react to its exit code
tools\pet.bat panel settings         # Open a specific panel page (overview / settings / devices / ...)
tools\pet.bat usage                  # Print current quota and today's usage
tools\pet.bat sessions               # Print active Claude / Codex sessions
tools\pet.bat widget CI Passing 600  # Pin a temporary custom widget in the panel
```

## 6. Diagnostics & Self-Check

Click **Self-Check** under **Settings (`⚙`) → Backup & Updates** (or run `tools\check.bat` / `python -m petapp.check`) to verify assets, hooks, local event port (`127.0.0.1:47828`), and copy a redacted diagnostic report in one click.
