# -*- coding: utf-8 -*-
"""Antigravity / Gemini 额度采集：本机 RPC 自动探测 + 可选 Google OAuth 直连。

两条通道完全不依赖 PySide6，方便独立单元测试：
1. 本机 RPC（默认优先、零配置）：发现本机运行中的 Antigravity CLI（agy / antigravity-cli）
   或桌面端 language_server，校验监听端口归属后调本地 RetrieveUserQuotaSummary，不耗 token。
2. 独立 OAuth（可选兜底）：通过本机 127.0.0.1 临时回调 + PKCE 登录 Google 账号，令牌存入
   SecretStore，关闭 CLI 后仍可直连 Cloud Code 额度接口。
"""

import base64
import hashlib
import http.server
import json
import math
import os
import re
import secrets
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

from . import winutil
from .common import make_direct_opener, make_url_opener, parse_iso

LS_SERVICE = "exa.language_server_pb.LanguageServerService"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"
API_BASE_URL = "https://cloudcode-pa.googleapis.com"
API_DAILY_BASE_URL = "https://daily-cloudcode-pa.googleapis.com"
API_DAILY_SANDBOX_BASE_URL = "https://daily-cloudcode-pa.sandbox.googleapis.com"

ANTIGRAVITY_CLIENT_VERSION = "2.23.1"
ANTIGRAVITY_USER_AGENT = f"antigravity/hub/{ANTIGRAVITY_CLIENT_VERSION}"
ANTIGRAVITY_GOOG_API_CLIENT = "gl-node/22.21.1"
ANTIGRAVITY_METADATA = {"ideType": "ANTIGRAVITY"}

# OAuth 客户端凭据不在仓库里硬编码，运行时优先读环境变量，其次从本机已安装的 Antigravity 自动提取
_OAUTH_CLIENT_ID_RE = re.compile(r"(?<![A-Za-z0-9_-])[0-9]+-[A-Za-z0-9_-]+\.apps\.googleusercontent\.com(?![A-Za-z0-9._-])")
_OAUTH_CLIENT_SECRET_RE = re.compile(r"(?<![A-Za-z0-9_-])GOCSPX-[A-Za-z0-9_-]{28}(?![A-Za-z0-9_-])")

SCOPES = (
    "https://www.googleapis.com/auth/cloud-platform",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/cclog",
    "https://www.googleapis.com/auth/experimentsandconfigs",
)

REFRESH_SAFETY_S = 60.0
QUOTA_GROUP_ORDER = ("gemini", "gemini 4 argon", "claude/gpt")
PROCESS_KIND_ORDER = ("app", "cli", "ide")
SESSION_ALIASES = frozenset(("session", "5h", "5-hour", "five hour", "five-hour"))
_HUB_FILE_RE = re.compile(r"^hub_(\d+)\.json$")
_CSRF_HEX_RE = re.compile(r"^[a-f0-9-]{32,}$", re.IGNORECASE)
_LS_CMD_RE = re.compile(r"(?:^|[\s/\\])language(?:_|-)server(?:[_-][a-z0-9]+)*(?:\.exe)?(?:\s|$)")
_CLI_BIN_RE = re.compile(r"(?:^|[/\\])(antigravity-cli|antigravity_cli)(?:[\s/\\]|$)")
_AGY_BIN_RE = re.compile(r"(?:^|[/\\])agy(?:\.exe)?(?:\s|$)")
_HUB_FLAG_RE = re.compile(r"(?:^|\s)--hub(?:\s|=|$)")
_STDIN_TOKEN_RE = re.compile(r"(?:^|\s)--read_host_bridge_token_from_stdin(?:\s|$)")
_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)


class AntigravityError(Exception):
    """带结构化错误类别的异常，可直接映射到 ProviderError。"""

    def __init__(self, kind, text="", retry_after=None):
        super().__init__(text or kind)
        self.kind = kind
        self.text = text or kind
        self.retry_after = retry_after


# ---------------------------------------------------------------------------
# 额度解析（纯函数）
# ---------------------------------------------------------------------------

def _clamp_frac(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str) and not value.strip():
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    return max(0.0, min(1.0, num))


def _parse_reset(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        num = float(value)
        if not math.isfinite(num) or num <= 0:
            return None
        return num / 1000.0 if num > 2e10 else num
    return parse_iso(str(value))


def _quota_remaining_fraction(bucket):
    if not isinstance(bucket, dict):
        return None
    direct = _clamp_frac(bucket.get("remainingFraction"))
    if direct is not None:
        return direct
    rem = bucket.get("remaining")
    if isinstance(rem, dict):
        nested = _clamp_frac(rem.get("remainingFraction"))
        if nested is not None:
            return nested
        if rem.get("case") == "remainingFraction":
            return _clamp_frac(rem.get("value"))
    return None


def _group_name(display_name):
    name = re.sub(r"\s+", " ", str(display_name or "").strip())
    low = name.lower()
    if re.match(r"^gemini(?:\s+models)?$", low):
        return "Gemini"
    if re.match(r"^claude\s*(?:and|&|/)\s*gpt(?:\s+models)?$", low):
        return "Claude/GPT"
    if low == "gemini 4 argon":
        return "Gemini 4 Argon"
    return name or "Quota"


def _group_rank(name):
    low = str(name or "").lower()
    try:
        return QUOTA_GROUP_ORDER.index(low)
    except ValueError:
        return len(QUOTA_GROUP_ORDER)


def _bucket_kind(bucket):
    if not isinstance(bucket, dict):
        return None
    cands = []
    for field in ("window", "bucketId", "displayName"):
        raw = str(bucket.get(field) or "").strip().lower().replace("_", "-")
        if not raw:
            continue
        cands.append(raw)
        if raw.endswith(" limit"):
            cands.append(raw[:-6])
    for cand in cands:
        if cand == "weekly" or cand.endswith("-weekly"):
            return "weekly"
        if cand in SESSION_ALIASES or any(cand.endswith("-" + a) for a in SESSION_ALIASES):
            return "session"
    return None


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_") or "quota"


def parse_quota_summary(payload):
    """解析 RetrieveUserQuotaSummary / retrieveUserQuotaSummary 返回的分组窗口。"""
    if not isinstance(payload, dict):
        return []
    summary = payload.get("response") or payload.get("summary") or payload
    groups = summary.get("groups") if isinstance(summary, dict) else None
    if not isinstance(groups, list):
        return []
    named = [(_group_name(g.get("displayName")), g.get("buckets")) for g in groups if isinstance(g, dict)]
    named.sort(key=lambda item: _group_rank(item[0]))
    out = []
    seen = set()
    for name, buckets in named:
        if not isinstance(buckets, list):
            continue
        sess, week = [], []
        for b in buckets:
            kind = _bucket_kind(b)
            if not kind or b.get("disabled") is True:
                continue
            frac = _quota_remaining_fraction(b)
            if frac is None:
                continue
            key = f"{_slug(name)}_{kind}"
            if key in seen:
                continue
            seen.add(key)
            period = "5 小时" if kind == "session" else "本周"
            win = {
                "key": key,
                "label": f"{name} {period}",
                "used": round((1.0 - frac) * 100.0, 2),
                "resets_at": _parse_reset(b.get("resetTime")),
                "unit": "%",
                "detail": str(b.get("description") or "").strip(),
            }
            (sess if kind == "session" else week).append(win)
        out.extend(sess)
        out.extend(week)
    return out


def _pool_for_model(label, model_id):
    lc = f"{label or ''} {model_id or ''}".lower()
    if "argon" in lc:
        return "Gemini 4 Argon"
    if "gemini" in lc and "pro" in lc:
        return "Gemini Pro"
    if "gemini" in lc and "flash" in lc:
        return "Gemini Flash"
    if "gemini" in lc:
        return "Gemini"
    return "Claude/GPT"


def models_from_available(payload):
    models = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(models, dict):
        return []
    out = []
    for mid, val in models.items():
        if not isinstance(val, dict) or not isinstance(val.get("quotaInfo"), dict):
            continue
        qi = val["quotaInfo"]
        out.append({
            "modelId": str(mid),
            "label": str(val.get("displayName") or val.get("label") or mid).strip(),
            "remainingFraction": _clamp_frac(qi.get("remainingFraction")),
            "resetTime": _parse_reset(qi.get("resetTime")),
        })
    return out


def models_from_buckets(payload):
    buckets = payload.get("buckets") if isinstance(payload, dict) else None
    if not isinstance(buckets, list):
        return []
    by_model = {}
    for b in buckets:
        if not isinstance(b, dict):
            continue
        mid = str(b.get("modelId") or "").strip()
        if not mid:
            continue
        frac = _clamp_frac(b.get("remainingFraction"))
        reset = _parse_reset(b.get("resetTime"))
        prev = by_model.get(mid)
        prev_f = prev["remainingFraction"] if prev and prev["remainingFraction"] is not None else float("inf")
        cur_f = frac if frac is not None else float("inf")
        if prev is None or cur_f < prev_f:
            by_model[mid] = {"modelId": mid, "label": mid, "remainingFraction": frac, "resetTime": reset}
    return list(by_model.values())


def merge_verified_models(available, verified):
    by_id = {m["modelId"].lower(): m for m in verified}
    merged = []
    for m in available:
        match = by_id.pop(m["modelId"].lower(), None)
        if not match:
            continue
        merged.append({
            "modelId": m["modelId"],
            "label": m["label"],
            "remainingFraction": match["remainingFraction"] if match["remainingFraction"] is not None else m["remainingFraction"],
            "resetTime": match["resetTime"] or m["resetTime"],
        })
    for m in by_id.values():
        if m["remainingFraction"] is not None:
            merged.append(m)
    return merged


def collapse_model_pools(models):
    """兼容旧版模型池：按模型族取最紧瓶颈（剩余最低；相同取最早重置）。"""
    pools = {}
    for m in models or []:
        frac = _clamp_frac(m.get("remainingFraction"))
        if frac is None:
            continue
        name = _pool_for_model(m.get("label"), m.get("modelId"))
        reset = m.get("resetTime")
        cur = pools.get(name)
        if cur is None or frac < cur["frac"] or (
            frac == cur["frac"] and reset and cur["resets_at"] and reset < cur["resets_at"]
        ):
            pools[name] = {"name": name, "frac": frac, "resets_at": reset, "model": m.get("modelId") or ""}
    order = ("Gemini Pro", "Gemini Flash", "Gemini", "Claude/GPT", "Gemini 4 Argon")
    out = []
    for name in order:
        p = pools.get(name)
        if not p:
            continue
        out.append({
            "key": "pool_" + _slug(name),
            "label": name,
            "used": round((1.0 - p["frac"]) * 100.0, 2),
            "resets_at": p["resets_at"],
            "unit": "%",
            "detail": "",
        })
    return out


# ---------------------------------------------------------------------------
# 通道 1：本机 RPC 自动探测（Antigravity CLI / 桌面端 / IDE）
# ---------------------------------------------------------------------------

def _unwrap_cmd(command):
    return re.sub(r'^"([^"]+)"(?=\s|$)', r"\1", str(command or "").strip()).lower()


def _extract_flag(flag, command):
    m = re.search(re.escape(flag) + r"[=\s]+([^\s\"']+)", str(command or ""), re.IGNORECASE)
    return m.group(1) if m else None


def _extract_port_flag(flag, command):
    raw = _extract_flag(flag, command)
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return None
    return n if 0 < n < 65536 else None


def classify_process(command):
    """识别进程类型：'app'（桌面端）/ 'cli'（agy 命令行）/ 'ide' / None。"""
    low = _unwrap_cmd(command)
    if not low:
        return None
    is_ls = bool(_LS_CMD_RE.search(low))
    if _CLI_BIN_RE.search(low):
        return "cli"
    if _AGY_BIN_RE.search(low) and (is_ls or bool(_HUB_FLAG_RE.search(low))):
        return "cli"
    is_ag = (
        ("--app_data_dir" in low and "antigravity" in low)
        or "/antigravity/" in low
        or "\\antigravity\\" in low
        or "/antigravity.app/" in low
    )
    if is_ls and is_ag:
        ide_markers = (
            "antigravity ide.app/",
            "antigravity ide.app\\",
            "--app_data_dir antigravity-ide",
            "--app_data_dir=antigravity-ide",
            "/extensions/antigravity/bin/language_server",
            "\\extensions\\antigravity\\bin\\language_server",
        )
        return "ide" if any(m in low for m in ide_markers) else "app"
    return None


def read_desktop_hubs(home_dir=None):
    """读取 ~/.gemini/antigravity/daemon/hub_<port>.json 描述符 -> {pid: {http_port, csrf_token}}。"""
    home = home_dir or os.path.expanduser("~")
    folder = os.path.join(home, ".gemini", "antigravity", "daemon")
    hubs = {}
    if not os.path.isdir(folder):
        return hubs
    try:
        names = os.listdir(folder)
    except OSError:
        return hubs
    for name in names:
        m = _HUB_FILE_RE.match(name)
        if not m:
            continue
        port = int(m.group(1))
        if not (0 < port < 65536):
            continue
        path = os.path.join(folder, name)
        try:
            st = os.lstat(path)
            if st.st_size > 4096:
                continue
            with open(path, "r", encoding="utf-8") as fh:
                obj = json.load(fh)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        pid = obj.get("pid")
        http_port = obj.get("httpPort")
        token = obj.get("csrfToken")
        if (
            not isinstance(pid, int) or pid <= 0
            or http_port != port
            or not isinstance(token, str) or not _CSRF_HEX_RE.match(token)
        ):
            continue
        prev = hubs.get(pid)
        if prev is None or st.st_mtime > prev["mtime"]:
            hubs[pid] = {"http_port": http_port, "csrf_token": token, "mtime": st.st_mtime}
    return hubs


def parse_process_entry(pid, command, desktop_hubs=None):
    """把 (pid, command_line) 解析成探测条目；非目标进程返回 None。"""
    if not isinstance(pid, int) or pid <= 0:
        return None
    kind = classify_process(command)
    if not kind:
        return None
    low = _unwrap_cmd(command)
    csrf = _extract_flag("--csrf_token", command) or ""
    is_hub = bool(_HUB_FLAG_RE.search(command))
    hub_port = _extract_port_flag("--hub-port", command)
    desktop_hub = None
    if not csrf and kind == "app" and _STDIN_TOKEN_RE.search(low) and _extract_flag("--app_data_dir", low) == "antigravity":
        desktop_hub = (desktop_hubs or {}).get(pid)
    if (kind != "cli" or is_hub) and not csrf and not desktop_hub:
        return None
    return {
        "pid": pid,
        "kind": kind,
        "csrf_token": csrf or (desktop_hub["csrf_token"] if desktop_hub else ""),
        "desktop_rpc_port": desktop_hub["http_port"] if desktop_hub else None,
        "hub_port": hub_port,
        "extension_port": _extract_port_flag("--extension_server_port", command),
    }


def detect_processes(home_dir=None, proc_iter=None):
    """扫描本机运行中的 Antigravity 进程，按 app → cli → ide 排序。"""
    hubs = read_desktop_hubs(home_dir)
    if proc_iter is None:
        try:
            import psutil
            proc_iter = psutil.process_iter(["pid", "name", "cmdline"])
        except Exception:
            return []
    found = []
    for item in proc_iter:
        try:
            info = item.info if hasattr(item, "info") else item
            pid = int(info.get("pid") or 0)
            name = str(info.get("name") or "").lower()
            if name and not any(k in name for k in ("language_server", "language-server", "agy", "antigravity")):
                continue
            cmd = info.get("cmdline")
            if isinstance(cmd, (list, tuple)):
                cmd = " ".join(str(x) for x in cmd)
            entry = parse_process_entry(pid, cmd or "", hubs)
            if entry:
                found.append(entry)
        except Exception:
            continue
    found.sort(key=lambda e: (PROCESS_KIND_ORDER.index(e["kind"]), e["pid"]))
    return found


def endpoint_candidates(proc_info, listen_ports):
    """根据进程信息和监听端口生成候选 RPC 端点（校验桌面 hub 端口归属）。"""
    ports = [int(p) for p in (listen_ports or []) if 0 < int(p) < 65536]
    if proc_info.get("desktop_rpc_port"):
        dp = int(proc_info["desktop_rpc_port"])
        return [{"scheme": "http", "port": dp, "csrf_token": proc_info.get("csrf_token", "")}] if dp in ports else []
    cands = []
    seen = set()

    def _add(scheme, port):
        key = (scheme, int(port))
        if key not in seen:
            seen.add(key)
            cands.append({"scheme": scheme, "port": int(port), "csrf_token": proc_info.get("csrf_token", "")})

    if proc_info.get("hub_port"):
        _add("https", proc_info["hub_port"])
        _add("http", proc_info["hub_port"])
    for p in ports:
        _add("https", p)
        _add("http", p)
    return cands


def _loopback_ssl_context():
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def rpc_call(endpoint, method, payload=None, timeout=5, opener=None):
    """向本机 127.0.0.1 RPC 端点发一次 Connect/JSON POST 请求（绕过代理）。"""
    scheme = endpoint["scheme"]
    port = int(endpoint["port"])
    url = f"{scheme}://127.0.0.1:{port}/{LS_SERVICE}/{method}"
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Connect-Protocol-Version": "1",
    }
    if endpoint.get("csrf_token"):
        headers["X-Codeium-Csrf-Token"] = endpoint["csrf_token"]
    body = json.dumps(payload or {}).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    call = opener or make_direct_opener(ssl_context=_loopback_ssl_context() if scheme == "https" else None)
    try:
        with call(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as err:
        if err.code in (401, 403):
            raise AntigravityError("login", f"本机 RPC 鉴权失败（{err.code}）")
        if err.code == 429:
            raise AntigravityError("rate", "额度接口被限流（429）")
        raise AntigravityError("server", f"本机 RPC 返回 {err.code}")
    except (urllib.error.URLError, OSError, ssl.SSLError):
        raise AntigravityError("net", "连不上本机 Antigravity 服务")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise AntigravityError("parse", "本机 RPC 返回的不是 JSON")


def _extract_identity(user_status_payload):
    us = (user_status_payload or {}).get("userStatus") or {}
    if not isinstance(us, dict):
        return "", ""
    email = str(us.get("email") or "").strip().lower()
    tier = (us.get("userTier") or {}).get("name") if isinstance(us.get("userTier"), dict) else ""
    plan_info = ((us.get("planStatus") or {}).get("planInfo") or {}) if isinstance(us.get("planStatus"), dict) else {}
    plan = str(
        tier
        or plan_info.get("planDisplayName")
        or plan_info.get("displayName")
        or plan_info.get("productName")
        or plan_info.get("planName")
        or ""
    ).strip()
    return email, plan


def probe_local_rpc(home_dir=None, detect_fn=None, ports_fn=None, rpc_fn=None):
    """通过本机运行中的 Antigravity CLI / 桌面端拿额度快照。"""
    procs = (detect_fn or detect_processes)(home_dir=home_dir)
    if not procs:
        raise AntigravityError("offline", "未检测到运行中的 Antigravity CLI 或桌面端")
    get_ports = ports_fn or winutil.listening_ports_for_pid
    do_rpc = rpc_fn or rpc_call
    last_err = AntigravityError("offline", "没找到可用的本机 Antigravity 端口")
    for proc in procs:
        ports = get_ports(proc["pid"], loopback_only=True)
        cands = endpoint_candidates(proc, ports)
        for ep in cands:
            try:
                summary = do_rpc(ep, "RetrieveUserQuotaSummary", {})
            except AntigravityError as err:
                last_err = err
                continue
            wins = parse_quota_summary(summary)
            if not wins:
                last_err = AntigravityError("parse", "本机接口未返回有效额度窗口")
                continue
            email, plan = "", ""
            try:
                status = do_rpc(ep, "GetUserStatus", {})
                email, plan = _extract_identity(status)
            except Exception:
                pass
            kind_label = {"app": "桌面端", "cli": "CLI", "ide": "IDE"}.get(proc["kind"], proc["kind"])
            return {
                "windows": wins,
                "email": email,
                "plan": plan,
                "source": "rpc",
                "source_label": f"本机 Antigravity {kind_label}",
            }
    raise last_err


# ---------------------------------------------------------------------------
# 通道 2：独立 Google OAuth（关闭 CLI 后仍可查）
# ---------------------------------------------------------------------------

def _candidate_oauth_files(environ=None, home_dir=None):
    import shutil
    env = os.environ if environ is None else environ
    home = home_dir or os.path.expanduser("~")
    paths = []
    explicit = str(env.get("ANTIGRAVITY_OAUTH_FILE") or "").strip()
    if explicit:
        paths.append(explicit)
    for exe in ("agy", "antigravity", "antigravity-cli"):
        found = shutil.which(exe)
        if found:
            real = os.path.realpath(found)
            paths.append(real)
            parent = os.path.dirname(real)
            for rel in (
                os.path.join("..", "resources", "app", "out", "main.js"),
                os.path.join("resources", "app", "out", "main.js"),
                os.path.join("..", "extensions", "antigravity", "bin", "language_server_windows_x64.exe"),
            ):
                paths.append(os.path.normpath(os.path.join(parent, rel)))
    roots = []
    for base in (env.get("LOCALAPPDATA"), env.get("PROGRAMFILES"), os.path.join(home, "AppData", "Local", "Programs")):
        if base:
            roots += [os.path.join(base, "Antigravity"), os.path.join(base, "Antigravity IDE")]
    roots += [
        "/Applications/Antigravity.app/Contents/Resources",
        os.path.join(home, "Applications", "Antigravity.app", "Contents", "Resources"),
    ]
    rels = (
        os.path.join("resources", "app", "out", "main.js"),
        os.path.join("app", "out", "main.js"),
        os.path.join("resources", "app", "extensions", "antigravity", "bin", "language_server_windows_x64.exe"),
        os.path.join("app", "extensions", "antigravity", "bin", "language_server_macos_arm"),
        os.path.join("app", "extensions", "antigravity", "bin", "language_server_macos_x64"),
    )
    for root in roots:
        for rel in rels:
            paths.append(os.path.join(root, rel))
    seen, out = set(), []
    for p in paths:
        key = os.path.normcase(os.path.abspath(p))
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def parse_oauth_client_from_text(text):
    text = str(text or "")
    ids = _OAUTH_CLIENT_ID_RE.findall(text)
    secs = _OAUTH_CLIENT_SECRET_RE.findall(text)
    if ids and secs:
        return ids[0], secs[0]
    return None


def oauth_client(environ=None, candidate_files=None):
    """按 环境变量 → 本机已安装的 Antigravity 文件 的顺序获取 OAuth 客户端凭据。"""
    env = os.environ if environ is None else environ
    cid = str(env.get("ANTIGRAVITY_OAUTH_CLIENT_ID") or "").strip()
    sec = str(env.get("ANTIGRAVITY_OAUTH_CLIENT_SECRET") or "").strip()
    if cid and sec:
        return cid, sec
    files = candidate_files if candidate_files is not None else _candidate_oauth_files(env)
    for path in files:
        try:
            st = os.stat(path)
            if not os.path.isfile(path) or st.st_size > 256 * 1024 * 1024:
                continue
            with open(path, "rb") as fh:
                raw = fh.read()
            found = parse_oauth_client_from_text(raw.decode("latin1"))
            if found:
                return found
        except OSError:
            continue
    raise AntigravityError(
        "login",
        "未检测到本机 Antigravity 客户端；请先安装 Antigravity 或配置 ANTIGRAVITY_OAUTH_CLIENT_ID / SECRET",
    )


def generate_pkce():
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def authorization_url(client_id, redirect_uri, state, code_challenge):
    params = urllib.parse.urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "select_account consent",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    })
    return f"{AUTH_URL}?{params}"


def _google_verification_required(code, body):
    if code != 403 or not isinstance(body, dict):
        return False
    err = body.get("error")
    detail = str(
        (err.get("message") if isinstance(err, dict) else err)
        or body.get("message")
        or body.get("error_description")
        or ""
    )
    if not re.search(r"\bverify (?:your )?account\b", detail, re.IGNORECASE):
        return False
    for raw_url in _URL_RE.findall(detail):
        try:
            if urllib.parse.urlparse(raw_url).hostname == "accounts.google.com":
                return True
        except ValueError:
            continue
    return False


def _retry_after(err):
    try:
        val = err.headers.get("Retry-After") if err.headers else None
        return float(val) if val else None
    except (TypeError, ValueError):
        return None


def _http_request_json(url, method="GET", headers=None, body_bytes=None, timeout=15, opener=None):
    call = opener or make_url_opener()
    req = urllib.request.Request(url, data=body_bytes, headers=dict(headers or {}, Accept="application/json"), method=method)
    try:
        with call(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as err:
        err_body = None
        try:
            err_body = json.loads(err.read().decode("utf-8", errors="replace"))
        except Exception:
            err_body = None
        if err.code in (400, 401):
            raise AntigravityError("expired", f"Google 授权已失效（{err.code}），请重新连接")
        if _google_verification_required(err.code, err_body):
            raise AntigravityError("verify", "Google 要求验证账号，请打开 Antigravity 完成验证后再刷新")
        if err.code == 403:
            raise AntigravityError("forbidden", "当前接口无权限（403）")
        if err.code == 429:
            raise AntigravityError("rate", "问得太勤被限流了，稍后再试", _retry_after(err))
        raise AntigravityError("server", f"Google 接口返回 {err.code}")
    except (urllib.error.URLError, OSError):
        raise AntigravityError("net", "连不上 Google，检查网络或代理设置")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise AntigravityError("parse", "Google 接口返回的不是 JSON")


def exchange_oauth_code(code, redirect_uri, code_verifier, client_id=None, client_secret=None, opener=None, now=None):
    cid, csec = (client_id, client_secret) if (client_id and client_secret) else oauth_client()
    form = urllib.parse.urlencode({
        "client_id": cid,
        "client_secret": csec,
        "code": code,
        "code_verifier": code_verifier,
        "grant_type": "authorization_code",
        "redirect_uri": redirect_uri,
    }).encode("utf-8")
    payload = _http_request_json(
        TOKEN_URL, method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        body_bytes=form, opener=opener,
    )
    access = str(payload.get("access_token") or "").strip()
    if not access:
        raise AntigravityError("expired", "Google 未返回访问令牌")
    now_s = time.time() if now is None else now
    cred = {
        "access_token": access,
        "refresh_token": str(payload.get("refresh_token") or "").strip(),
        "expires_at": now_s + max(0.0, float(payload.get("expires_in") or 0)),
        "client_id": cid,
        "client_secret": csec,
        "project_id": "",
        "email": "",
    }
    try:
        info = _http_request_json(USERINFO_URL, headers={"Authorization": "Bearer " + access}, opener=opener)
        cred["email"] = str(info.get("email") or "").strip().lower()
    except Exception:
        pass
    return cred


def refresh_oauth_credential(cred, on_renew=None, opener=None, now=None):
    if not isinstance(cred, dict):
        raise AntigravityError("login", "还没连接 Google 账号")
    now_s = time.time() if now is None else now
    access = str(cred.get("access_token") or "").strip()
    expires_at = float(cred.get("expires_at") or 0.0)
    if access and (expires_at <= 0 or expires_at - now_s > REFRESH_SAFETY_S):
        return dict(cred)
    refresh = str(cred.get("refresh_token") or "").strip()
    cid = str(cred.get("client_id") or "").strip()
    csec = str(cred.get("client_secret") or "").strip()
    if not (cid and csec):
        cid, csec = oauth_client()
    if not refresh:
        raise AntigravityError("expired", "Google 登录已过期，请重新连接")
    form = urllib.parse.urlencode({
        "client_id": cid,
        "client_secret": csec,
        "refresh_token": refresh,
        "grant_type": "refresh_token",
    }).encode("utf-8")
    payload = _http_request_json(
        TOKEN_URL, method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        body_bytes=form, opener=opener,
    )
    new_access = str(payload.get("access_token") or "").strip()
    if not new_access:
        raise AntigravityError("expired", "Google 刷新令牌失败，请重新连接")
    updated = dict(cred)
    updated["access_token"] = new_access
    if payload.get("refresh_token"):
        updated["refresh_token"] = str(payload["refresh_token"]).strip()
    updated["expires_at"] = now_s + max(0.0, float(payload.get("expires_in") or 0))
    if on_renew is not None:
        on_renew(updated)
    return updated


def start_oauth_login(on_url=None, timeout=180, opener=None):
    """起一次性本机 127.0.0.1 回调服务器，拉起浏览器完成 Google OAuth PKCE 登录。"""
    cid, csec = oauth_client()
    state = secrets.token_hex(32)
    verifier, challenge = generate_pkce()
    done = threading.Event()
    result = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            qs = urllib.parse.parse_qs(parsed.query)
            got_state = (qs.get("state") or [""])[0]
            if got_state != state:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"Invalid OAuth state.")
                return
            err = (qs.get("error") or [""])[0]
            code = (qs.get("code") or [""])[0]
            if err or not code:
                result["error"] = err or "missing_code"
                html = "<html><meta charset='utf-8'><body><h3>授权未完成，可以关掉这个页面了。</h3></body></html>"
            else:
                result["code"] = code
                html = "<html><meta charset='utf-8'><body><h3>Antigravity / Gemini 已授权，请回到桌宠查看额度。</h3></body></html>"
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            done.set()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    port = srv.server_address[1]
    redirect_uri = f"http://127.0.0.1:{port}/callback"
    url = authorization_url(cid, redirect_uri, state, challenge)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        if on_url is not None:
            on_url(url)
        else:
            webbrowser.open(url)
        if not done.wait(timeout):
            raise AntigravityError("net", "等待浏览器授权超时")
    finally:
        srv.shutdown()
        srv.server_close()
    if result.get("error"):
        raise AntigravityError("login", f"授权被取消或失败（{result['error']}）")
    return exchange_oauth_code(result["code"], redirect_uri, verifier, cid, csec, opener=opener)


def _cloudcode_post(path, access_token, body, base_url=API_BASE_URL, opener=None):
    return _http_request_json(
        base_url + path,
        method="POST",
        headers={
            "Authorization": "Bearer " + access_token,
            "Content-Type": "application/json",
            "User-Agent": ANTIGRAVITY_USER_AGENT,
            "x-goog-api-client": ANTIGRAVITY_GOOG_API_CLIENT,
        },
        body_bytes=json.dumps(body or {}).encode("utf-8"),
        opener=opener,
    )


def _extract_project_id(load_resp, cred):
    if isinstance(load_resp, dict):
        proj = load_resp.get("cloudaicompanionProject")
        if isinstance(proj, str) and proj.strip():
            return proj.strip()
        if isinstance(proj, dict) and str(proj.get("id") or "").strip():
            return str(proj["id"]).strip()
    return str((cred or {}).get("project_id") or "").strip()


def _extract_plan(load_resp):
    if not isinstance(load_resp, dict):
        return ""
    for key in ("paidTier", "currentTier"):
        tier = load_resp.get(key)
        if isinstance(tier, dict) and str(tier.get("name") or "").strip():
            return str(tier["name"]).strip()
    return ""


def fetch_oauth_quota(cred, on_renew=None, opener=None, now=None):
    """用已存 Google OAuth 凭据直连 Cloud Code 额度接口。"""
    cred = refresh_oauth_credential(cred, on_renew=on_renew, opener=opener, now=now)
    token = cred["access_token"]
    load_resp = {}
    try:
        load_resp = _cloudcode_post("/v1internal:loadCodeAssist", token, {"metadata": ANTIGRAVITY_METADATA},
                                    base_url=API_BASE_URL, opener=opener)
    except AntigravityError as err:
        if err.kind in ("expired", "verify", "rate"):
            raise
    project_id = _extract_project_id(load_resp, cred)
    if project_id and project_id != cred.get("project_id"):
        cred = dict(cred, project_id=project_id)
        if on_renew is not None:
            on_renew(cred)
    plan = _extract_plan(load_resp)
    email = str(cred.get("email") or "").strip().lower()
    body = {"project": project_id} if project_id else {}

    # 1. 优先查分组额度汇总（daily 与 CLI 额度窗口一致，失败回退 prod）
    for base in (API_DAILY_BASE_URL, API_BASE_URL):
        try:
            summary = _cloudcode_post("/v1internal:retrieveUserQuotaSummary", token, body, base_url=base, opener=opener)
            wins = parse_quota_summary(summary)
            if wins:
                return {"windows": wins, "email": email, "plan": plan, "source": "oauth", "source_label": "Google 账号直连"}
        except AntigravityError as err:
            if err.kind in ("expired", "verify", "rate"):
                raise

    # 2. 兜底查 availableModels / retrieveUserQuota
    models = []
    for base in (API_BASE_URL, API_DAILY_BASE_URL, API_DAILY_SANDBOX_BASE_URL):
        try:
            avail = _cloudcode_post("/v1internal:fetchAvailableModels", token, body, base_url=base, opener=opener)
            models = models_from_available(avail)
            if models:
                break
        except AntigravityError as err:
            if err.kind in ("expired", "verify", "rate"):
                raise
    if models and all(m["remainingFraction"] is not None and m["remainingFraction"] >= 0.999 for m in models):
        try:
            raw_b = _cloudcode_post("/v1internal:retrieveUserQuota", token, body, base_url=API_BASE_URL, opener=opener)
            verified = models_from_buckets(raw_b)
            if verified:
                models = merge_verified_models(models, verified)
        except AntigravityError as err:
            if err.kind in ("expired", "verify", "rate"):
                raise
    if not models:
        try:
            raw_b = _cloudcode_post("/v1internal:retrieveUserQuota", token, body, base_url=API_BASE_URL, opener=opener)
            models = models_from_buckets(raw_b)
        except AntigravityError as err:
            if err.kind in ("expired", "verify", "rate"):
                raise
    wins = collapse_model_pools(models)
    if not wins:
        raise AntigravityError("parse", "Google 接口未返回有效额度窗口")
    return {"windows": wins, "email": email, "plan": plan, "source": "oauth", "source_label": "Google 账号直连"}
