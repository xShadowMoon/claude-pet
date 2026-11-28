# -*- coding: utf-8 -*-
"""额度的命令行兜底：让命令行版 Claude Code 自己跑一次 /usage，把结果读回来。

什么时候用：令牌找不到、过期了、或者接口说令牌失效。Claude Code 启动时会自己续期，
所以这样既能拿到额度，又顺带把令牌续上，桌宠自己从不碰 refresh token。

怎么做到"不留痕迹"：
- 在桌宠自己的空目录 data/claude-probe 里跑，不会混进你的项目；
- --no-session-persistence + CLAUDE_CODE_SKIP_PROMPT_HISTORY=1：不写对话记录和历史；
- --setting-sources user --strict-mcp-config --tools ""：不加载项目设置和 MCP，不给任何工具；
- --settings '{"disableAllHooks": true}'：不触发你的 hook，桌宠也就不会把它当成一个真会话；
- /usage 是本地命令，不调用模型，不花 token。
"""

import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import time

from .common import data_path

IS_WIN = sys.platform.startswith("win")
TIMEOUT_S = 30
PROBE_ENV = "CLAUDE_PET_PROBE"

FIVE_HOUR_S = 5 * 3600
WEEK_S = 7 * 86400


class CliError(Exception):
    pass


def probe_dir():
    path = data_path("claude-probe")
    os.makedirs(path, exist_ok=True)
    return path


def is_probe_cwd(cwd):
    """hook 里带来的工作目录是不是桌宠自己的探测目录（以防万一 hook 还是被触发了）。"""
    if not cwd:
        return False
    try:
        a = os.path.normcase(os.path.abspath(str(cwd)))
        b = os.path.normcase(os.path.abspath(probe_dir()))
    except Exception:
        return False
    return a == b


def find_claude(which=None, exists=None, environ=None):
    """找命令行版 claude。优先原生安装的 claude.exe，其次 PATH 里的。"""
    which = which or shutil.which
    exists = exists or os.path.isfile
    environ = os.environ if environ is None else environ
    home = environ.get("USERPROFILE") or environ.get("HOME") or os.path.expanduser("~")
    candidates = []
    if IS_WIN:
        candidates.append(os.path.join(home, ".local", "bin", "claude.exe"))
    else:
        candidates.append(os.path.join(home, ".local", "bin", "claude"))
        candidates.append(os.path.join(home, ".claude", "local", "claude"))
    for path in candidates:
        if exists(path):
            return path
    for name in (("claude.exe", "claude.cmd", "claude") if IS_WIN else ("claude",)):
        hit = which(name)
        if hit:
            return hit
    if IS_WIN and environ.get("APPDATA"):
        path = os.path.join(environ["APPDATA"], "npm", "claude.cmd")
        if exists(path):
            return path
    return None


def build_command(exe):
    return [exe, "--setting-sources", "user",
            "--settings", json.dumps({"disableAllHooks": True}),
            "--strict-mcp-config", "--tools", "", "--allowed-tools", "",
            "--no-session-persistence", "-p", "--", "/usage"]


def build_env(base=None):
    env = dict(os.environ if base is None else base)
    env["CLAUDE_CODE_SKIP_PROMPT_HISTORY"] = "1"
    env["DISABLE_AUTOUPDATER"] = "1"
    env[PROBE_ENV] = "1"
    # 桌宠可能是被某个 Claude Code 会话叫醒的，会继承那个会话的环境变量；
    # 去掉它们，别让探测进程以为自己是那个会话的子进程。登录令牌和配置目录保留。
    keep = {"CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_SKIP_PROMPT_HISTORY"}
    for name in list(env):
        if (name.startswith("CLAUDE_CODE_") and name not in keep) or name in ("CLAUDECODE", "CLAUDE_PID"):
            env.pop(name, None)
    return env


def run_usage(exe=None, runner=None):
    """跑一次 claude -p /usage，返回它打印的文字。"""
    exe = exe or find_claude()
    if not exe:
        raise CliError("没找到命令行版 claude")
    runner = runner or subprocess.run
    kwargs = dict(cwd=probe_dir(), env=build_env(), stdin=subprocess.DEVNULL,
                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=TIMEOUT_S)
    if IS_WIN:
        kwargs["creationflags"] = 0x08000000          # CREATE_NO_WINDOW：别闪黑框
    try:
        proc = runner(build_command(exe), **kwargs)
    except subprocess.TimeoutExpired:
        raise CliError("命令行版 claude 半分钟没回话")
    except OSError as err:
        raise CliError(f"启动命令行版 claude 失败：{err.__class__.__name__}")
    out = _decode(proc.stdout) + "\n" + _decode(proc.stderr)
    return out


def _decode(raw):
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


# ---------------------------------------------------------------------------
# 解析 /usage 的文字输出
# ---------------------------------------------------------------------------

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")
_PCT = re.compile(r"([0-9]{1,3}(?:\.[0-9]+)?)\s*%")
_RESETS = re.compile(r"resets?\b[:\s]*([^\r\n·|]*)", re.I)
_MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
_LOGIN_WORDS = ("not logged in", "please run /login", "invalid api key", "login required",
                "oauth token has expired", "authentication_error")


def _compact(line):
    return re.sub(r"[^a-z0-9%]", "", line.lower())


def _section(line):
    c = _compact(line)
    if c.startswith("currentsession"):
        return "five_hour"
    if c.startswith("currentweek"):
        rest = c[len("currentweek"):]
        if rest == "" or rest.startswith("allmodels") or rest[:1].isdigit():
            return "seven_day"
        if rest.startswith("opus"):
            return "seven_day_opus"
        if rest.startswith("sonnet"):
            return "seven_day_sonnet"
    return None


_TZ = re.compile(r"\(\s*([A-Za-z_]+(?:/[A-Za-z0-9_+\-]+)+|UTC|GMT)\s*\)")


def _zone(text):
    """括号里写的时区（比如 America/Los_Angeles）；认不出来或者系统没有时区库就返回 None，按本机时区算。"""
    m = _TZ.search(str(text or ""))
    if not m:
        return None
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(m.group(1))
    except Exception:
        return None


def parse_reset(text, now=None):
    """把 "6pm"、"6:30pm"、"Oct 29, 6pm"、"Oct 29" 这类重置时间转成 Unix 秒。
    后面括号里写了时区（"(America/Los_Angeles)"）就按那个时区，否则按本机时区。"""
    now = time.time() if now is None else now
    tz = _zone(text)
    t = re.sub(r"\(.*?\)", "", str(text or "")).strip().lower().strip(" .,")
    t = t.replace("at ", "")
    base = datetime.datetime.fromtimestamp(now, tz) if tz else datetime.datetime.fromtimestamp(now)
    m = re.match(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)$", t)
    if m:
        hour = int(m.group(1)) % 12 + (12 if m.group(3) == "pm" else 0)
        cand = base.replace(hour=hour, minute=int(m.group(2) or 0), second=0, microsecond=0)
        if cand.timestamp() <= now:
            cand += datetime.timedelta(days=1)
        return cand.timestamp()
    m = re.match(r"^([a-z]{3,4})[a-z]*\.?\s+(\d{1,2})(?:,?\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?)?$", t)
    if m and m.group(1)[:3] in _MONTHS:
        month = _MONTHS[m.group(1)[:3]]
        hour = 0
        if m.group(3):
            hour = int(m.group(3))
            if m.group(5):
                hour = hour % 12 + (12 if m.group(5) == "pm" else 0)
        try:
            cand = base.replace(month=month, day=int(m.group(2)), hour=hour,
                                minute=int(m.group(4) or 0), second=0, microsecond=0)
        except ValueError:
            return None
        if cand.timestamp() < now - 86400:
            cand = cand.replace(year=cand.year + 1)
        return cand.timestamp()
    return None


_SIGNIN = re.compile(r"^\s*warning\s*:\s*(.*sign[- ]?in.*)$", re.I)
_BETWEEN = re.compile(r"between\s+(.+?)\s+and\s+(.+?)(?:\s*[.;]\s|\s*[.;]?$|\s*,\s+(?:run|please|use)\b)", re.I)


def parse_signin_warning(text, now=None):
    """/usage 开头那行 "Warning: this sign-in ends between … and …"：登录快到期了，要重新登录。
    返回 {"text": 原文, "from": 秒或 None, "to": 秒或 None}，没有这行返回 None。"""
    for line in str(text or "").replace("\r", "\n").split("\n"):
        line = _ANSI.sub("", line).strip()
        m = _SIGNIN.match(line)
        if not m:
            continue
        out = {"text": line[:300], "from": None, "to": None}
        b = _BETWEEN.search(m.group(1))
        if b:
            tz_tail = _TZ.search(m.group(1))
            tail = f" ({tz_tail.group(1)})" if tz_tail else ""
            out["from"] = parse_reset(b.group(1) + ("" if "(" in b.group(1) else tail), now)
            out["to"] = parse_reset(b.group(2) + ("" if "(" in b.group(2) else tail), now)
        return out
    return None


def signin_note(warn, now=None):
    """给界面的一句中文提醒；过了期限或者没有提醒返回空字符串。"""
    if not warn:
        return ""
    now = time.time() if now is None else now
    if warn.get("to") and warn["to"] < now - 86400:
        return ""
    def fmt(t):
        d = datetime.datetime.fromtimestamp(t)
        return f"{d.month}月{d.day}日 {d:%H:%M}"
    if warn.get("from") and warn.get("to"):
        when = f"会在 {fmt(warn['from'])} 到 {fmt(warn['to'])} 之间到期"
    elif warn.get("to"):
        when = f"最晚 {fmt(warn['to'])} 到期"
    else:
        when = "快到期了"
    return f"命令行版 Claude Code 的登录{when}，到时候在终端里运行 claude auth login 重新登录一次"


def parse_usage_text(text, now=None):
    """从 /usage 的输出里抠出各个额度窗口：[{key, used, resets_at}]。"""
    lines = [_ANSI.sub("", ln).rstrip() for ln in str(text or "").replace("\r", "\n").split("\n")]
    found = {}
    for i, line in enumerate(lines):
        key = _section(line)
        if not key or key in found:
            continue
        used, reset = None, None
        for j in range(i, min(len(lines), i + 12)):
            if j > i and _section(lines[j]):
                break
            ln = lines[j]
            if used is None:
                pm = _PCT.search(ln)
                if pm:
                    n = float(pm.group(1))
                    low = ln.lower()
                    if any(w in low for w in ("left", "remaining", "available")):
                        used = max(0.0, 100.0 - n)
                    else:
                        used = n
            if reset is None:
                rm = _RESETS.search(ln)
                if rm and rm.group(1).strip():
                    reset = parse_reset(rm.group(1), now)
        if used is not None:
            found[key] = {"key": key, "used": min(100.0, used), "resets_at": reset}
    return list(found.values())


def fetch(exe=None, runner=None, now=None):
    """跑一次并解析，返回和接口一样格式的额度快照。拿不到抛 CliError。"""
    from .usage import WINDOW_LABELS      # 避免循环导入
    text = run_usage(exe, runner)
    wins = parse_usage_text(text, now)
    if not wins:
        low = text.lower()
        if any(w in low for w in _LOGIN_WORDS):
            raise CliError("命令行版也没登录，在命令行里运行 claude 登录一次")
        raise CliError("没从 /usage 的输出里读到额度")
    order = list(WINDOW_LABELS)
    for w in wins:
        w["label"] = WINDOW_LABELS.get(w["key"], "其它限额")
    wins.sort(key=lambda w: order.index(w["key"]) if w["key"] in order else 99)
    return {"fetched_at": time.time() if now is None else now, "source": "cli", "plan": "",
            "windows": wins, "money": [], "extra": {}, "breakdown": [],
            "signin_warning": parse_signin_warning(text, now)}
