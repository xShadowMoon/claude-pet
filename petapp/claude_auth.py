# -*- coding: utf-8 -*-
"""按顺序找 Claude Code 的登录令牌，只读不写。

找的顺序（哪个先找到能用的就用哪个）：

1. 环境变量 CLAUDE_CODE_OAUTH_TOKEN（`claude setup-token` 生成的长期令牌）
2. ~/.claude/.credentials.json（命令行版 Claude Code 平时存的地方）
3. Windows 凭据管理器（有的 Claude Code 版本在 Windows 上存这里）

桌宠**不会**自己用 refresh token 去换新令牌，也不会往这些地方写任何东西：
refresh token 只能用一次，桌宠和 Claude Code 抢着换会把你登出。令牌过期了，
就交给 usage_cli.py 跑一次命令行版 Claude Code，让它自己续期。

令牌只放在内存里，不写日志、不显示在界面上。
"""

import json
import os
import sys
import time

from .common import claude_home, load_json

IS_WIN = sys.platform.startswith("win")

ENV_TOKEN = "CLAUDE_CODE_OAUTH_TOKEN"
# Windows 凭据管理器里可能用的名字。Claude Code 不同版本写法不一样，挨个试。
WIN_TARGET = "Claude Code-credentials"


def win_targets(environ=None):
    environ = os.environ if environ is None else environ
    user = environ.get("USERNAME") or environ.get("USER") or ""
    names = [WIN_TARGET]
    if user:
        names += [f"{WIN_TARGET}:{user}", f"{WIN_TARGET}/{user}"]
    return names
EXPIRY_MARGIN_S = 60          # 离过期不到一分钟就当它已经过期
SOON_S = 10 * 60              # 十分钟内过期算"快过期"

SOURCE_LABELS = {
    "env": "环境变量 CLAUDE_CODE_OAUTH_TOKEN",
    "file": "~/.claude/.credentials.json",
    "wincred": "Windows 凭据管理器",
}


class Credential:
    """一份登录信息。repr 里故意不带令牌，免得被打印进日志。"""

    __slots__ = ("token", "expires", "plan", "source", "has_refresh")

    def __init__(self, token, expires=0.0, plan="", source="file", has_refresh=False):
        self.token = token
        self.expires = float(expires or 0.0)     # Unix 秒；0 表示不知道 / 不过期
        self.plan = plan or ""
        self.source = source
        self.has_refresh = bool(has_refresh)

    @property
    def label(self):
        return SOURCE_LABELS.get(self.source, self.source)

    def expired(self, now=None):
        now = time.time() if now is None else now
        return bool(self.expires) and self.expires < now + EXPIRY_MARGIN_S

    def expires_soon(self, now=None):
        now = time.time() if now is None else now
        return bool(self.expires) and self.expires < now + SOON_S

    def fingerprint(self):
        """用来判断令牌换没换过，不暴露令牌本身。"""
        import hashlib
        return hashlib.sha256(self.token.encode("utf-8")).hexdigest()[:12]

    def __repr__(self):
        return f"<Credential 来源={self.source} 过期={int(self.expires)}>"


def _from_oauth_blob(data, source):
    """Claude Code 存登录信息的格式：{"claudeAiOauth": {"accessToken", "expiresAt"(毫秒), ...}}。"""
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            return None
    if not isinstance(data, dict):
        return None
    oauth = data.get("claudeAiOauth") or data.get("oauth") or data
    if not isinstance(oauth, dict):
        return None
    token = oauth.get("accessToken")
    if not token or not isinstance(token, str):
        return None
    expires = oauth.get("expiresAt") or 0
    try:
        expires = float(expires)
    except (TypeError, ValueError):
        expires = 0.0
    if expires > 2e10:                  # 毫秒 -> 秒
        expires /= 1000.0
    return Credential(token, expires, oauth.get("subscriptionType") or "", source,
                      bool(oauth.get("refreshToken")))


def from_env(environ=None):
    environ = os.environ if environ is None else environ
    token = (environ.get(ENV_TOKEN) or "").strip()
    if not token:
        return None
    return Credential(token, 0.0, "", "env")


def from_file(path=None):
    path = path or os.path.join(claude_home(), ".credentials.json")
    return _from_oauth_blob(load_json(path), "file")


def _read_wincred(target):
    """用 Windows 自带的 CredReadW 读一条通用凭据，读不到返回 None。"""
    import ctypes
    from ctypes import wintypes

    class FILETIME(ctypes.Structure):
        _fields_ = [("lo", wintypes.DWORD), ("hi", wintypes.DWORD)]

    class CREDENTIALW(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
            ("LastWritten", FILETIME), ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR),
        ]

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    ptr = ctypes.POINTER(CREDENTIALW)()
    CRED_TYPE_GENERIC = 1
    if not advapi.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(ptr)):
        return None
    try:
        cred = ptr.contents
        raw = bytes(cred.CredentialBlob[:cred.CredentialBlobSize])
    finally:
        advapi.CredFree(ptr)
    for enc in ("utf-8", "utf-16-le"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return None


def from_wincred(reader=None, targets=None):
    targets = targets or win_targets()
    if reader is None:
        if not IS_WIN:
            return None
        reader = _read_wincred
    for target in targets:
        try:
            text = reader(target)
        except Exception:
            text = None
        if not text:
            continue
        cred = _from_oauth_blob(text.strip("\x00"), "wincred")
        if cred:
            return cred
    return None


def find_all(environ=None, path=None, wincred_reader=None):
    """按顺序列出找到的全部登录信息（包括已经过期的）。"""
    out = []
    for cred in (from_env(environ), from_file(path), from_wincred(wincred_reader)):
        if cred is not None:
            out.append(cred)
    return out


def find(environ=None, path=None, wincred_reader=None, now=None):
    """挑一份能用的：先挑没过期的；都过期了就返回第一份（让调用的人知道是"过期"不是"没登录"）。"""
    found = find_all(environ, path, wincred_reader)
    for cred in found:
        if not cred.expired(now):
            return cred
    return found[0] if found else None
