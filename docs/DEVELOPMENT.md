# Development & Packaging Guide

**English** | [简体中文](DEVELOPMENT.zh-CN.md)

## Repository Structure (`src/` Layout)

```text
claude-pet/
├── src/petapp/          # Application source code, providers, CLI & entrypoints
│   ├── main.py          # GUI entry point (`python -m petapp`)
│   ├── cli_entry.py     # Unified CLI dispatcher (bundled as claude-pet-cli.exe)
│   ├── window.py        # Pet widget, physics, event handling, tray & menu
│   ├── panel.py         # Unified dashboard, settings & visual skin slot editor
│   ├── updater.py       # GitHub Release checker & lock-safe PowerShell self-updater
│   ├── animator.py      # Multi-skin GIF animator & slot replacement helpers
│   ├── sprite_slicer.py # Zero-dependency chroma-key slicer & pure-Python GIF89a writer
│   └── providers/       # Pluggable quota providers (claude, codex, antigravity, deepseek, custom)
├── packaging/           # PyInstaller spec (`claude-pet.spec`) & ZIP builder (`build_release.py`)
├── scripts/             # Windows `.bat`/`.cmd` and Unix `.sh` launcher & hook scripts
├── assets/default/      # Built-in original 16-bit pixel pet animations
├── docs/                # Layered user, configuration, development & prompt documentation
├── tests/               # Unit tests (no Pillow dependency; single QApplication in test_strip.py)
└── pyproject.toml       # PEP 621 project metadata & src/ package configuration
```

## Running from Source

Requires Python 3.9+.

```bash
# 1. Install in editable mode (registers `petapp` from src/)
pip install -e .

# 2. Launch the desktop pet
python -m petapp

# Or run directly without editable install:
PYTHONPATH=src python -m petapp
```

On Windows, you can also double-click `scripts/install.bat` and `scripts/run.bat` (or `scripts/run-debug.bat` to keep the console window open).

## Running Tests

Tests run headless via Qt's `offscreen` platform plugin on both Linux and Windows:

```bash
python -m compileall -q src packaging tests
PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
```

> Note: Keep all Qt widget tests inside `tests/test_strip.py` (which owns the single `QApplication` instance) and keep runtime/test code Pillow-free.

## Building the Windows Portable ZIP Locally

```bash
pip install -e . pyinstaller
python packaging/build_release.py --version v0.4.7
```

Outputs:
- `dist/claude-pet/` — Standalone portable folder (`claude-pet.exe`, `claude-pet-cli.exe`, `_internal/`, launcher scripts, `assets/default/`, `docs/ASSET-PROMPTS.md`).
- `dist/claude-pet-v0.4.7-win-x64.zip` + `.sha256` checksum.

## Automated Releases (GitHub Actions)

- **CI** (`.github/workflows/ci.yml`): Runs compile checks and all unit tests on `ubuntu-latest` and `windows-latest` for every push to `main` and every pull request.
- **Release** (`.github/workflows/release.yml`): Triggered on `v*` tags or manual `workflow_dispatch`. Builds the portable Windows ZIP, smoke-tests both `claude-pet-cli.exe` and `claude-pet.exe` startup, and publishes the GitHub Release with SHA-256 checksums.
