# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 6 便携版打包配置：同时生成 claude-pet.exe（无黑框 GUI）与 claude-pet-cli.exe（命令行工具），
共享同一个 _internal 运行库目录，体积只占一份 PySide6。"""

from PyInstaller.utils.hooks import collect_data_files

block_cipher = None

COMMON_HIDDEN = [
    "tzdata",
    "zoneinfo",
    "psutil",
    "petapp",
    "petapp.providers",
    "petapp.providers.claude",
    "petapp.providers.codex",
    "petapp.providers.deepseek",
    "petapp.providers.antigravity",
    "petapp.providers.copilot",
    "petapp.providers.custom",
    "petapp.brand_icons",
    "petapp.brand_icons_data",
    "petapp.dialogue",
    "petapp.hotkeys",
    "petapp.reports",
    "petapp.sprite_slicer",
    "petapp.updater",
    "petapp.onboarding",
    "petapp.dashboard",
    "petapp.unified_stats",
]

CLI_HIDDEN = COMMON_HIDDEN + [
    "petapp.main",
    "petapp.cli_entry",
    "petapp.install_hooks",
    "petapp.check",
    "petapp.pet_cli",
    "petapp.agent",
    "petapp.statusline",
]

# 仅使用 PySide6.QtCore / QtGui / QtWidgets，排除用不到的重型模块减小体积
EXCLUDES = [
    "tkinter",
    "_tkinter",
    "unittest",
    "pytest",
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DRender",
    "PySide6.QtBluetooth",
    "PySide6.QtCharts",
    "PySide6.QtConcurrent",
    "PySide6.QtDBus",
    "PySide6.QtDataVisualization",
    "PySide6.QtDesigner",
    "PySide6.QtGraphs",
    "PySide6.QtGraphsWidgets",
    "PySide6.QtHelp",
    "PySide6.QtHttpServer",
    "PySide6.QtLocation",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtNetwork",
    "PySide6.QtNetworkAuth",
    "PySide6.QtNfc",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtPositioning",
    "PySide6.QtPrintSupport",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuick3D",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuickWidgets",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtSensors",
    "PySide6.QtSerialBus",
    "PySide6.QtSerialPort",
    "PySide6.QtSpatialAudio",
    "PySide6.QtSql",
    "PySide6.QtStateMachine",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtTest",
    "PySide6.QtTextToSpeech",
    "PySide6.QtUiTools",
    "PySide6.QtWebChannel",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebSockets",
    "PySide6.QtXml",
]

TZ_DATAS = collect_data_files("tzdata")

a_gui = Analysis(
    ["../src/petapp/main.py"],
    pathex=["../src"],
    binaries=[],
    datas=TZ_DATAS,
    hiddenimports=COMMON_HIDDEN,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=0,
)

a_cli = Analysis(
    ["../src/petapp/cli_entry.py"],
    pathex=["../src"],
    binaries=[],
    datas=TZ_DATAS,
    hiddenimports=CLI_HIDDEN,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=0,
)


def _dedup(items):
    seen = set()
    out = []
    for entry in items:
        key = entry[0]
        if key not in seen:
            seen.add(key)
            out.append(entry)
    return out


pyz_gui = PYZ(a_gui.pure, a_gui.zipped_data, cipher=block_cipher)
pyz_cli = PYZ(a_cli.pure, a_cli.zipped_data, cipher=block_cipher)

exe_gui = EXE(
    pyz_gui,
    a_gui.scripts,
    [],
    exclude_binaries=True,
    name="claude-pet",
    icon="../assets/default/app.ico",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)

exe_cli = EXE(
    pyz_cli,
    a_cli.scripts,
    [],
    exclude_binaries=True,
    name="claude-pet-cli",
    icon="../assets/default/app.ico",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe_gui,
    exe_cli,
    _dedup(list(a_gui.binaries) + list(a_cli.binaries)),
    _dedup(list(a_gui.datas) + list(a_cli.datas)),
    strip=False,
    upx=False,
    name="claude-pet",
)
