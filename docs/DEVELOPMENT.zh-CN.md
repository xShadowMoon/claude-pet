# 开发、测试与打包指南

[English](DEVELOPMENT.md) | **简体中文**

## 仓库目录结构（标准 `src/` Layout）

```text
claude-pet/
├── src/petapp/          # 核心源码、额度插件与命令行入口
│   ├── main.py          # GUI 主入口（支持 `python -m petapp`）
│   ├── cli_entry.py     # 统一 CLI 分发器（打包为 claude-pet-cli.exe）
│   ├── window.py        # 桌宠主窗口、物理互动、事件反应与托盘菜单
│   ├── panel.py         # 用量仪表盘、统一设置页与 3×3 可视化换皮编辑器
│   ├── updater.py       # GitHub Release 检测与带文件锁校验的 PowerShell 自更新器
│   ├── animator.py      # 多皮肤动画解码器与动作槽位替换工具
│   ├── sprite_slicer.py # 零 Pillow 依赖的绿幕抠底切图器与纯 Python GIF89a 编码器
│   └── providers/       # 可插拔额度来源（claude / codex / antigravity / deepseek / custom）
├── packaging/           # PyInstaller 打包配置（claude-pet.spec）与 ZIP 构建脚本（build_release.py）
├── scripts/             # Windows `.bat`/`.cmd` 与 Unix `.sh` 启动/hook 包装脚本
├── assets/default/      # 内置原创 16-bit 像素默认角色素材
├── docs/                # 分层文档（配置、开发、AI 提示词、更新日志）
├── tests/               # 单元测试（零 Pillow 依赖，统一在 test_strip.py 中维护单一 QApplication）
└── pyproject.toml       # PEP 621 项目元数据与 src/ 包发现配置
```

## 从源码运行

需要 Python 3.9 或更高版本：

```bash
# 1. 可编辑模式安装（自动注册 src/petapp 包与依赖）
pip install -e .

# 2. 启动桌宠
python -m petapp

# 也可不安装直接运行：
PYTHONPATH=src python -m petapp
```

Windows 下也可直接双击 `scripts\install.bat` 安装依赖，再双击 `scripts\run.bat` 启动（排障用 `scripts\run-debug.bat`）。

## 运行测试

所有测试在 Ubuntu 和 Windows 下均使用 Qt `offscreen` 模式无头执行：

```bash
python -m compileall -q src packaging tests
PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
```

> 约定：所有 Qt 控件测试集中在 `tests/test_strip.py`（共享唯一 `QApplication` 实例），运行时与测试代码不强依赖 Pillow。

## 本地打包 Windows 便携版 ZIP

```bash
pip install -e . pyinstaller
python packaging/build_release.py --version v0.4.7
```

构建产物：
- `dist/claude-pet/`：完整免安装便携目录（`claude-pet.exe`、`claude-pet-cli.exe`、`_internal/`、启动脚本、`assets/default/`、`docs/ASSET-PROMPTS.md`）。
- `dist/claude-pet-v0.4.7-win-x64.zip` 与 `.sha256` 校验文件。

## 自动化 CI 与发版

- **CI**（`.github/workflows/ci.yml`）：每次 push 到 `main` 或发起 PR 自动在 `ubuntu-latest` 与 `windows-latest` 执行编译检查与全套单元测试。
- **Release**（`.github/workflows/release.yml`）：推送 `v*` 标签或手动 `workflow_dispatch` 自动构建便携版 ZIP、执行 `claude-pet-cli.exe` 与 `claude-pet.exe` 真实启动冒烟测试，并发布 GitHub Release。
