# -*- coding: utf-8 -*-
"""兜底：读 Claude Code 自己写的会话状态文件 ~/.claude/sessions/<进程号>.json。

新版 Claude Code 会在这里记下每个正在跑的会话是 waiting（等你）、busy（在干活）还是 idle。
平时桌宠靠 hook 知道这些；万一 hook 漏了（比如在终端里弹的确认框没走 PermissionRequest），
就看这个文件补上"等你确认"。只读，不改。桌面版 Claude 自己的会话（entrypoint 是
claude-desktop）不算，那些不归桌宠管。
"""

import glob
import json
import os
import time

from .common import claude_home

FRESH_S = 6 * 3600       # 太久没更新的文件多半是进程已经没了，不信它


def sessions_dir():
    return os.path.join(claude_home(), "sessions")


def read_statuses(folder=None, now=None):
    """返回 {sessionId: {"status", "cwd", "pid"}}，只收最近更新过的。"""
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
        pid = os.path.splitext(os.path.basename(path))[0]
        out[str(sid)] = {"status": status, "cwd": data.get("cwd") or "", "pid": pid}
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
