# Contributing to Claude Pet

Thank you for contributing! Please follow these guidelines to keep the repository clean, consistent, and maintainable.

## Commit Message Convention (Conventional Commits)

All commit messages and pull request titles **must** follow the [Conventional Commits 1.0.0](https://www.conventionalcommits.org/) specification in **English**:

```text
<type>(<optional-scope>): <short imperative summary>
```

### Allowed Types

| Type | Purpose |
| --- | --- |
| `feat` | A new user-facing feature |
| `fix` | A bug fix |
| `refactor` | Code or directory restructuring without changing external behavior |
| `docs` | Documentation-only changes |
| `test` | Adding or updating tests |
| `build` | Packaging, PyInstaller spec, or dependency changes |
| `ci` | GitHub Actions workflow or CI configuration changes |
| `chore` | Routine maintenance tasks |

### Examples

```text
feat(skins): add 3x3 inline visual action slot editor
fix(updater): verify binary unlock before replacing _internal on Windows
refactor(layout): migrate Python package to standard src/ layout
docs(readme): split user quickstart into bilingual README and docs/
```

## Language Separation

- **Commits, PR titles, and CI logs**: English (Conventional Commits).
- **Documentation**: Keep English (`*.md`) and Simplified Chinese (`*.zh-CN.md`) in separate files with top-of-page switcher links instead of mixing both languages in the same paragraph.
- **User-facing UI**: Keep UI labels concise, icon-driven, and pure Chinese (avoid appending raw English API error prose into Chinese UI widgets).

## Repository Layout

- `src/petapp/` — All Python application source code and CLI entrypoints.
- `packaging/` — PyInstaller spec and Windows portable ZIP build script.
- `scripts/` — Windows `.bat`/`.cmd` and Unix `.sh` launcher/hook shims.
- `docs/` — Layered guides (`CONFIGURATION`, `DEVELOPMENT`, `ASSET-PROMPTS`, `CHANGELOG`).
- `tests/` — Unit tests (must pass on both Ubuntu and Windows with `QT_QPA_PLATFORM=offscreen` and zero Pillow dependency).

## Before Opening a PR

```bash
python -m compileall -q src packaging tests
PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
```
