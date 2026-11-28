# -*- coding: utf-8 -*-
"""兜底：读 Claude Code 自己写的会话状态文件 ~/.claude/sessions/<进程号>.json。

新版 Claude Code 会在这里记下每个正在跑的会话是 waiting（等你）、busy（在干活）还是 idle。
平时桌宠靠 hook 知道这些；万一 hook 漏了（比如在终端里弹的确认框没走 PermissionRequest），
就看这个文件补上"等你确认"。只读，不改。桌面版 Claude 自己的会话（entrypoint 是
claude-desktop）不算，那些不归桌宠管。

进程号会被系统回收再分给别的程序，所以只在"这个进程号还活着，而且它的启动时间和文件里的
procStart 对得上"时才信这个文件；对不上（进程已经退出、进程号被别人占了、procStart 看不懂）
就当没有。
"""

import datetime
import glob
import json
import os
import time

from .common import claude_home

try:
    import psutil
except ImportError:          # 没装 psutil 就没法核对进程，整个兜底不启用
    psutil = None

FRESH_S = 6 * 3600       # 太久没更新的文件多半是进程已经没了，不信它
START_SLACK_S = 3.0      # 进程启动时间允许差几秒（各处取时间的精度不一样）


def proc_start_seconds(value):
    """把文件里的 procStart 换成 Unix 秒。认得：秒、毫秒、Windows FILETIME（100 纳秒）、
    ISO 时间字符串。看不懂返回 None。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        try:
            value = float(text)
        except ValueError:
            try:
                dt = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                return None
            if dt.tzinfo is None:
                dt = dt.astimezone()
            return dt.timestamp()
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v > 1e16:                       # FILETIME：从 1601 年起的 100 纳秒
        return v / 1e7 - 11644473600
    if v > 1e14:                       # 微秒
        return v / 1e6
    if v > 1e11:                       # 毫秒
        return v / 1000.0
    if v > 1e8:                        # 秒
        return v
    return None


def process_start(pid):
    """系统里这个进程号的启动时间（Unix 秒）；进程不在了或查不到返回 None。"""
    if psutil is None:
        return None
    try:
        return psutil.Process(int(pid)).create_time()
    except Exception:
        return None


def process_matches(pid, proc_start, probe=None):
    """进程号还活着，而且启动时间对得上 procStart，才算是写这个文件的那个 Claude Code。"""
    want = proc_start_seconds(proc_start)
    if want is None:
        return False
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    have = (probe or process_start)(pid)
    if have is None:
        return False
    return abs(have - want) <= START_SLACK_S


def sessions_dir():
    return os.path.join(claude_home(), "sessions")


def read_statuses(folder=None, now=None, probe=None):
    """返回 {sessionId: {"status", "cwd", "pid"}}，只收最近更新过、进程还对得上的。

    probe(pid) -> 启动时间，测试里可以换掉。"""
    folder = folder or sessions_dir()
    now = time.time() if now is None else now
    out = {}
    for path in glob.glob(os.path.join(folder, "*.json")):
        try:
            if now - os.path.getmtime(path) > FRESH_S:
                continue
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        if str(data.get("entrypoint") or "") == "claude-desktop":
            continue
        sid = data.get("sessionId")
        status = str(data.get("status") or "").lower()
        if not sid or status not in ("waiting", "busy", "idle"):
            continue
        pid = data.get("pid") or os.path.splitext(os.path.basename(path))[0]
        if not process_matches(pid, data.get("procStart"), probe):
            continue                   # 进程没了或者进程号换了主人，文件里的状态不算数
        out[str(sid)] = {"status": status, "cwd": data.get("cwd") or "", "pid": str(pid)}
    return out


def apply_statuses(tracker, statuses, pending_sids=(), now=None, grace_s=3.0):
    """把状态文件里的 waiting 补到会话上；文件说不等了，就撤掉自己补的。返回有没有改动。"""
    now = time.time() if now is None else now
    changed = False
    for sid, s in tracker.sessions.items():
        if getattr(s, "provider", "claude") != "claude":
            continue
        info = statuses.get(sid)
        status = info["status"] if info else None
        if status == "waiting":
            if s.state != "waiting" and sid not in pending_sids and now - s.last_event_at > grace_s:
                s.state = "waiting"
                s.kind = "waiting"
                s.waiting_for = "等你在终端里确认"
                s.file_waiting = True
                changed = True
        elif s.file_waiting:
            s.file_waiting = False
            if s.state == "waiting":
                s.state = "working" if status == "busy" else "idle"
                s.kind = s.state
                s.waiting_for = ""
                changed = True
    return changed
