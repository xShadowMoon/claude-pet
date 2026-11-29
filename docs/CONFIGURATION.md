# Configuration & Integrations

**English** | [简体中文](CONFIGURATION.zh-CN.md)

## 1. Connecting Claude Code (Hooks & Status Line)

Run `install-hooks.bat` (portable ZIP) or `scripts/install-hooks.bat` / `python -m petapp.install_hooks` (from source). It backs up `~/.claude/settings.json` before writing:

- **15 async lifecycle hooks**: session start/end, prompts, tool calls/failures, notifications, subagents, compaction, turn completion, and tasks. All run asynchronously and always exit `0` when the pet is closed.
- **Permission approval hook** (`PermissionRequest`): shows an interactive approval card above the pet.
- **Terminal status line**: displays model, context %, 5-hour / weekly quota, and forwards official quota data to the pet (leaves any existing custom status line untouched).

### Useful Options

```bash
python -m petapp.install_hooks --project        # Install only for current project's .claude/settings.json
python -m petapp.install_hooks --port 50000     # Use a custom local event port
python -m petapp.install_hooks --no-approve     # Skip approval cards
python -m petapp.install_hooks --no-statusline  # Skip terminal status line
python -m petapp.install_hooks --show           # Preview JSON without modifying files
python -m petapp.install_hooks --remove         # Remove only entries added by Claude Pet
```

## 2. Quota Providers & Proxy

Click **`＋`** in the panel's provider bar to enable or configure additional providers:

- **Codex**: Enable/disable in **Settings (`⚙`) → Integrations & Sync**. Reads local `~/.codex/sessions` and queries `account/rateLimits/read` automatically without extra API keys. Disabled Codex is hidden from both the panel bar and top strip.
- **Gemini (Antigravity)**: Zero-config local RPC discovery when `agy` CLI or Antigravity desktop is running, with optional Google OAuth PKCE login fallback.
- **DeepSeek**: Paste your API key (stored in Windows Credential Manager, never logged or displayed in plain text). Automatically prioritizes currencies with non-zero balance and hides `$0.00` balances.
- **Custom HTTP APIs**: Built-in presets for OpenRouter, NewAPI, SiliconFlow, and Kimi. Supports `GET` / `POST`, custom headers, JSON dot-path extraction, reset timestamp paths, and live connection testing.
- **Global Proxy & Alerts**: Configure an HTTP/SOCKS proxy for external quota APIs (never affects local loopback RPC or LAN sync), low-quota alert thresholds, and 100% refill notifications.

## 3. Multi-Device Usage Sync

1. On your primary PC, enable **Sync Hub** under **Settings (`⚙`) → Integrations & Sync** and click **Address & Secret**.
2. On another machine, run `agent.bat` (or `python -m petapp.agent`) and enter the LAN / Tailscale address and secret.
3. Only anonymous per-message hashes, token counts, model names, and leaf project names are synced — never conversation text, code, file paths, or credentials.

## 4. CLI Remote Control (`pet.bat` / `python -m petapp.pet_cli`)

```bash
pet.bat focus                  # Start a Pomodoro focus session
pet.bat rest                   # Switch to resting pose
pet.bat done "Build passed"    # Play celebration with custom bubble text
pet.bat say "Hello!"           # Show a custom speech bubble
pet.bat run pytest -q          # Run a command and react to its exit code
pet.bat panel settings         # Open a specific panel page
pet.bat usage                  # Print current quota and today's usage
pet.bat sessions               # Print active Claude / Codex sessions
pet.bat widget CI Passing 600  # Pin a temporary custom widget in the panel
```

## 5. Self-Check (`check.bat` / `python -m petapp.check`)

Verifies Python environment, dependencies, assets, hooks, local event port (`127.0.0.1:47828`), and sends a test wave event end to end.
