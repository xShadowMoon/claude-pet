# -*- coding: utf-8 -*-
"""Windows 全局快捷键（老板键隐藏/呼出、勿扰快速切换）。

零额外依赖：Windows 下直接通过 user32.RegisterHotKey + Qt nativeEventFilter 监听 WM_HOTKEY；
非 Windows 平台安全降级为空实现，不报错。
"""

import ctypes
import sys

IS_WIN = sys.platform.startswith("win")

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_MOD_MAP = {
    "alt": MOD_ALT,
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
    "meta": MOD_WIN,
}

_MOD_ORDER = (
    (MOD_CONTROL, "Ctrl"),
    (MOD_ALT, "Alt"),
    (MOD_SHIFT, "Shift"),
    (MOD_WIN, "Win"),
)

_SPECIAL_VK = {
    "SPACE": 0x20,
    "ESC": 0x1B,
    "TAB": 0x09,
    "HOME": 0x24,
    "END": 0x23,
    "INSERT": 0x2D,
    "DELETE": 0x2E,
}
for _i in range(1, 13):
    _SPECIAL_VK[f"F{_i}"] = 0x6F + _i

BOSS_KEY_CHOICES = (
    ("", "关闭"),
    ("Alt+Shift+P", "Alt+Shift+P（默认）"),
    ("Ctrl+Shift+P", "Ctrl+Shift+P"),
    ("Ctrl+Alt+P", "Ctrl+Alt+P"),
    ("Ctrl+Shift+H", "Ctrl+Shift+H"),
    ("Alt+Shift+H", "Alt+Shift+H"),
)

DND_KEY_CHOICES = (
    ("", "关闭"),
    ("Alt+Shift+D", "Alt+Shift+D（默认）"),
    ("Ctrl+Shift+D", "Ctrl+Shift+D"),
    ("Ctrl+Alt+D", "Ctrl+Alt+D"),
    ("Alt+Shift+M", "Alt+Shift+M"),
)

PET_HIDE_KEY_CHOICES = (
    ("", "关闭"),
    ("Alt+Shift+S", "Alt+Shift+S"),
    ("Ctrl+Shift+S", "Ctrl+Shift+S"),
    ("Ctrl+Alt+S", "Ctrl+Alt+S"),
)

THEME_KEY_CHOICES = (
    ("", "关闭"),
    ("Alt+Shift+T", "Alt+Shift+T"),
    ("Ctrl+Shift+T", "Ctrl+Shift+T"),
    ("Ctrl+Alt+T", "Ctrl+Alt+T"),
)


def parse_shortcut(spec):
    """解析 'Alt+Shift+P' -> (modifiers_bitmask, vk_code, canonical_label)。空串或非法返回 None。"""
    raw = str(spec or "").strip()
    if not raw:
        return None
    parts = [p.strip() for p in raw.split("+") if p.strip()]
    if len(parts) < 2:
        return None
    mods = 0
    vk = None
    key_label = ""
    for part in parts[:-1]:
        flag = _MOD_MAP.get(part.lower())
        if not flag:
            return None
        mods |= flag
    if not mods:
        return None
    tail = parts[-1].upper()
    if len(tail) == 1 and (("A" <= tail <= "Z") or ("0" <= tail <= "9")):
        vk = ord(tail)
        key_label = tail
    elif tail in _SPECIAL_VK:
        vk = _SPECIAL_VK[tail]
        key_label = tail
    else:
        return None
    labels = [name for bit, name in _MOD_ORDER if mods & bit]
    labels.append(key_label)
    return mods, vk, "+".join(labels)


if IS_WIN:
    from ctypes import wintypes

    class _MSG(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("message", wintypes.UINT),
            ("wParam", wintypes.WPARAM),
            ("lParam", wintypes.LPARAM),
            ("time", wintypes.DWORD),
            ("pt", wintypes.POINT),
        ]


class GlobalHotkeyManager:
    """管理多个全局快捷键，支持热更新、冲突检测与退出清理。"""

    def __init__(self, app=None):
        self._app = app
        self._filter = None
        self._next_id = 0x4A01
        self._by_name = {}     # name -> {"id": int, "spec": str, "cb": callable, "ok": bool, "error": str}
        self._by_id = {}       # id -> name

    def _ensure_filter(self):
        if not IS_WIN or self._filter is not None:
            return
        from PySide6.QtCore import QAbstractNativeEventFilter
        from PySide6.QtWidgets import QApplication

        app = self._app or QApplication.instance()
        if app is None:
            return

        mgr = self

        class _WinHotkeyFilter(QAbstractNativeEventFilter):
            def nativeEventFilter(self, eventType, message):
                if eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                    try:
                        msg = ctypes.cast(int(message), ctypes.POINTER(_MSG)).contents
                        if msg.message == WM_HOTKEY:
                            mgr._dispatch(int(msg.wParam))
                            return True, 0
                    except Exception:
                        pass
                return False, 0

        self._filter = _WinHotkeyFilter()
        app.installNativeEventFilter(self._filter)
        self._app = app

    def _dispatch(self, hid):
        name = self._by_id.get(hid)
        if not name:
            return
        entry = self._by_name.get(name)
        if entry and callable(entry.get("cb")):
            try:
                entry["cb"]()
            except Exception:
                pass

    def unregister(self, name):
        old = self._by_name.pop(name, None)
        if not old:
            return
        hid = old.get("id")
        if hid is not None:
            self._by_id.pop(hid, None)
            if IS_WIN and old.get("ok"):
                try:
                    ctypes.windll.user32.UnregisterHotKey(None, hid)
                except Exception:
                    pass

    def register(self, name, spec, callback):
        """注册或更新名为 name 的快捷键；spec 为空则注销。返回 (ok, message)。"""
        self.unregister(name)
        raw = str(spec or "").strip()
        if not raw:
            self._by_name[name] = {"id": None, "spec": "", "cb": callback, "ok": True, "error": ""}
            return True, "已关闭"
        parsed = parse_shortcut(raw)
        if not parsed:
            self._by_name[name] = {"id": None, "spec": raw, "cb": callback, "ok": False, "error": "格式无效"}
            return False, "快捷键格式无效"
        mods, vk, label = parsed
        if not IS_WIN:
            self._by_name[name] = {"id": None, "spec": label, "cb": callback, "ok": False, "error": "仅 Windows 支持"}
            return False, "全局快捷键仅在 Windows 生效"
        self._ensure_filter()
        hid = self._next_id
        self._next_id += 1
        try:
            ok = bool(ctypes.windll.user32.RegisterHotKey(None, hid, mods | MOD_NOREPEAT, vk))
        except Exception as exc:
            self._by_name[name] = {"id": None, "spec": label, "cb": callback, "ok": False, "error": str(exc)}
            return False, f"注册失败：{exc}"
        if not ok:
            self._by_name[name] = {"id": None, "spec": label, "cb": callback, "ok": False, "error": "已被其他软件占用"}
            return False, f"{label} 已被其他软件占用，请换一组"
        self._by_name[name] = {"id": hid, "spec": label, "cb": callback, "ok": True, "error": ""}
        self._by_id[hid] = name
        return True, f"已生效（{label}）"

    def status(self, name):
        entry = self._by_name.get(name)
        if not entry:
            return {"spec": "", "ok": True, "error": ""}
        return {"spec": entry["spec"], "ok": bool(entry["ok"]), "error": entry["error"]}

    def stop(self):
        for name in list(self._by_name):
            self.unregister(name)
        if self._filter is not None and self._app is not None:
            try:
                self._app.removeNativeEventFilter(self._filter)
            except Exception:
                pass
        self._filter = None
