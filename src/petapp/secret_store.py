# -*- coding: utf-8 -*-
"""存 API 密钥这类东西：Windows 上放进"凭据管理器"，拿不到就放 data/secrets.json（data/ 不进 git）。

只有这里读写密钥。密钥不写日志、不显示明文；界面上只说"已保存"。
"""

import json
import os
import sys

from .common import data_path, load_json, save_json

TARGET_PREFIX = "claude-pet/"


class _WinCred:
    """用 Windows 凭据管理器（generic 凭据），目标名是 claude-pet/<名字>。"""

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ctypes = ctypes

        class FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

        class CREDENTIALW(ctypes.Structure):
            _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
                        ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
                        ("LastWritten", FILETIME), ("CredentialBlobSize", wintypes.DWORD),
                        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", wintypes.DWORD),
                        ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                        ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]

        self.CREDENTIALW = CREDENTIALW
        adv = ctypes.WinDLL("advapi32", use_last_error=True)
        self.read = adv.CredReadW
        self.read.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                              ctypes.POINTER(ctypes.POINTER(CREDENTIALW))]
        self.read.restype = wintypes.BOOL
        self.write = adv.CredWriteW
        self.write.argtypes = [ctypes.POINTER(CREDENTIALW), wintypes.DWORD]
        self.write.restype = wintypes.BOOL
        self.delete = adv.CredDeleteW
        self.delete.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        self.delete.restype = wintypes.BOOL
        self.free = adv.CredFree
        self.free.argtypes = [ctypes.c_void_p]

    def get(self, name):
        ctypes = self.ctypes
        ptr = ctypes.POINTER(self.CREDENTIALW)()
        if not self.read(TARGET_PREFIX + name, 1, 0, ctypes.byref(ptr)):
            return None
        try:
            c = ptr.contents
            raw = ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize)
            return raw.decode("utf-16-le")
        finally:
            self.free(ptr)

    def set(self, name, value):
        ctypes = self.ctypes
        blob = value.encode("utf-16-le")
        buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        cred = self.CREDENTIALW()
        cred.Type = 1                         # CRED_TYPE_GENERIC
        cred.TargetName = TARGET_PREFIX + name
        cred.CredentialBlobSize = len(blob)
        cred.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
        cred.Persist = 2                      # CRED_PERSIST_LOCAL_MACHINE：只在这台电脑
        cred.UserName = "claude-pet"
        return bool(self.write(ctypes.byref(cred), 0))

    def remove(self, name):
        return bool(self.delete(TARGET_PREFIX + name, 1, 0))


class _FileStore:
    """兜底：data/secrets.json。data/ 不进 git，也不会被同步出去。"""

    def __init__(self, path=None):
        self.path = path or data_path("secrets.json")

    def _all(self):
        data = load_json(self.path, {})
        return data if isinstance(data, dict) else {}

    def get(self, name):
        val = self._all().get(name)
        return val if isinstance(val, str) else None

    def set(self, name, value):
        data = self._all()
        data[name] = value
        save_json(self.path, data)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass
        return True

    def remove(self, name):
        data = self._all()
        if name in data:
            del data[name]
            save_json(self.path, data)
        return True


class SecretStore:
    """先用凭据管理器，不行就用文件。where() 告诉界面现在存在哪儿。"""

    def __init__(self, primary=None, fallback=None):
        if primary is None and sys.platform.startswith("win"):
            try:
                primary = _WinCred()
            except Exception:
                primary = None
        self.primary = primary or None          # 传 False 表示不用凭据管理器（测试用）
        self.fallback = fallback or _FileStore()
        self.last_where = ""

    def get(self, name):
        if self.primary is not None:
            try:
                val = self.primary.get(name)
                if val:
                    self.last_where = "cred"
                    return val
            except Exception:
                pass
        val = self.fallback.get(name)
        if val:
            self.last_where = "file"
        return val

    def set(self, name, value):
        value = str(value or "").strip()
        if not value:
            return self.remove(name)
        if self.primary is not None:
            try:
                if self.primary.set(name, value):
                    self.fallback.remove(name)       # 存进凭据管理器了，文件里的旧的删掉
                    self.last_where = "cred"
                    return "cred"
            except Exception:
                pass
            # 主凭据库写入失败时，清除主库里的旧值，避免 get() 继续读到旧的错误密钥
            try:
                self.primary.remove(name)
            except Exception:
                pass
        self.fallback.set(name, value)
        self.last_where = "file"
        return "file"

    def remove(self, name):
        if self.primary is not None:
            try:
                self.primary.remove(name)
            except Exception:
                pass
        self.fallback.remove(name)
        return ""

    def has(self, name):
        return bool(self.get(name))

    def get_json(self, name, default=None):
        raw = self.get(name)
        if not raw:
            return default
        try:
            return json.loads(raw)
        except ValueError:
            return default

    def set_json(self, name, value):
        return self.set(name, json.dumps(value, ensure_ascii=False, separators=(",", ":")))


WHERE_TEXT = {"cred": "存在 Windows 凭据管理器里", "file": "存在本机 data 文件夹里（凭据管理器用不了）", "": "还没保存"}


class MemoryStore:
    """测试用：只在内存里。"""

    def __init__(self):
        self.data = {}

    def get(self, name):
        return self.data.get(name)

    def set(self, name, value):
        self.data[name] = value
        return True

    def remove(self, name):
        self.data.pop(name, None)
        return True
