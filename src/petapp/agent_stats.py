# -*- coding: utf-8 -*-
"""多 Agent 本地用量扫描 + 通用自助接入（Gemini CLI / Cursor / OpenCode / Webhook / CLI）。

职责：
1. 零配置扫描本地 Gemini CLI 会话日志（~/.gemini/tmp/*/chats/*.json）与通过 /agent/event 汇报的通用 Agent 用量；
2. 提供 Gemini CLI Hooks 一键安装/状态检测（写入 ~/.gemini/settings.json）；
3. 为 Cursor / OpenCode / Gemini CLI / Windsurf / 任意脚本生成可直接复制粘贴的接入配置与测试载荷。
"""

import datetime
import json
import os
import shutil
import time
from pathlib import Path

from .common import DATA_DIR, day_key, load_json, parse_iso, save_json

AGENT_USAGE_FILE = os.path.join(DATA_DIR, "agent_usage.json")

AGENT_META = {
    "gemini_cli": ("Gemini CLI", "✦", (94, 154, 248)),
    "cursor":     ("Cursor",     "◈", (124, 156, 255)),
    "opencode":   ("OpenCode",   "⌘", (84, 196, 136)),
    "windsurf":   ("Windsurf",   "≈", (72, 196, 214)),
    "cline":      ("Cline",      "⚡", (238, 176, 72)),
    "custom_agent": ("自定义 Agent", "🔌", (184, 140, 242)),
}

AGENT_TEMPLATES = (
    ("gemini_cli", "Gemini CLI（支持一键写入 Hook）"),
    ("cursor",     "Cursor（Hooks / 规则命令）"),
    ("opencode",   "OpenCode（插件 / 事件回调）"),
    ("windsurf",   "Windsurf / Cline / Aider"),
    ("webhook",    "任意自定义 Agent（HTTP Webhook）"),
    ("cli",        "命令行 / 脚本一行联动"),
)


def _date_keys(range_key, all_dates, today=None):
    today = today or datetime.date.today()
    if range_key == "r1":
        return [today.isoformat()]
    if range_key == "r7":
        return [(today - datetime.timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    if range_key == "r30":
        return [(today - datetime.timedelta(days=i)).isoformat() for i in range(29, -1, -1)]
    if range_key == "rmonth":
        return [today.replace(day=i).isoformat() for i in range(1, today.day + 1)]
    if not all_dates:
        return [today.isoformat()]
    try:
        first = datetime.date.fromisoformat(min(all_dates))
    except ValueError:
        first = today
    span = max(1, (today - first).days + 1)
    return [(first + datetime.timedelta(days=i)).isoformat() for i in range(span)]


def _extract_gemini_tokens(msg):
    """兼容 Gemini CLI 聊天 JSON 中常见的 tokens 字段格式。"""
    tok = msg.get("tokens") if isinstance(msg, dict) else None
    if not isinstance(tok, dict):
        tok = msg.get("usageMetadata") if isinstance(msg, dict) else None
    if not isinstance(tok, dict):
        return 0, 0, 0, 0
    inp = max(0, int(tok.get("input") or tok.get("promptTokenCount") or tok.get("input_tokens") or 0))
    out_t = max(0, int(tok.get("output") or tok.get("candidatesTokenCount") or tok.get("output_tokens") or 0))
    cached = max(0, int(tok.get("cached") or tok.get("cachedContentTokenCount") or 0))
    thoughts = max(0, int(tok.get("thoughts") or tok.get("thoughtsTokenCount") or 0))
    total = max(0, int(tok.get("total") or tok.get("totalTokenCount") or 0))
    if total <= 0:
        total = inp + out_t + thoughts
    return inp, out_t + thoughts, cached, total


def scan_gemini_cli_stats(home_dir=None, today=None):
    """扫描 ~/.gemini/tmp/*/chats/*.json 汇总 Gemini CLI 本地 Token 与模型用量。"""
    base = Path(os.path.expanduser("~") if home_dir is None else str(home_dir))
    tmp_root = base / ".gemini" / "tmp"
    days = {}
    sessions = []
    if not tmp_root.is_dir():
        return {"ready": True, "at": time.time(), "days": {}, "sessions": [], "found": False}

    found = False
    for chat_file in sorted(tmp_root.glob("*/chats/*.json")):
        try:
            raw = json.loads(chat_file.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            continue
        if not isinstance(raw, dict):
            continue
        msgs = raw.get("messages")
        if not isinstance(msgs, list) or not msgs:
            continue
        found = True
        sid = str(raw.get("sessionId") or chat_file.stem)
        title = ""
        sess_tok = 0
        sess_msgs = 0
        proj = chat_file.parent.parent.name
        if len(proj) >= 32 and all(c in "0123456789abcdefABCDEF" for c in proj):
            proj = "Gemini CLI"
        fallback_ts = chat_file.stat().st_mtime

        for m in msgs:
            if not isinstance(m, dict):
                continue
            mtype = str(m.get("type") or m.get("role") or "").lower()
            if not title and mtype == "user":
                content = m.get("content")
                if isinstance(content, str) and content.strip():
                    title = content.strip().splitlines()[0][:40]
            inp, out_t, cached, total = _extract_gemini_tokens(m)
            if total <= 0:
                continue
            ts = parse_iso(m.get("timestamp")) or fallback_ts
            dk = day_key(ts)
            model = str(m.get("model") or raw.get("model") or "gemini").strip()
            day_rec = days.setdefault(dk, {
                "tokens": 0, "cost": 0.0, "in": 0, "out": 0, "cached": 0, "msgs": 0, "models": {}, "projects": {},
            })
            day_rec["tokens"] += total
            day_rec["in"] += inp
            day_rec["out"] += out_t
            day_rec["cached"] += cached
            day_rec["msgs"] += 1
            mv = day_rec["models"].setdefault(model, [0, 0])
            mv[0] += total
            mv[1] += 1
            pv = day_rec["projects"].setdefault(proj, [0, 0.0])
            pv[0] += total
            sess_tok += total
            sess_msgs += 1

        if sess_tok > 0:
            sessions.append({
                "id": sid,
                "provider": "antigravity",
                "icon": "✦",
                "title": title or sid[:12],
                "tokens": sess_tok,
                "cost": 0.0,
                "msgs": sess_msgs,
            })

    sessions.sort(key=lambda s: -s["tokens"])
    return {
        "ready": True,
        "at": time.time(),
        "found": found,
        "days": days,
        "sessions": sessions[:10],
    }


def record_webhook_usage(agent, tokens=0, cost=0.0, model="", project="", title="", path=None, now=None):
    """把外部 Agent 通过 /agent/event 汇报的用量累加到 data/agent_usage.json。"""
    tok = max(0, int(tokens or 0))
    cst = max(0.0, float(cost or 0.0))
    if tok <= 0 and cst <= 0.0:
        return False
    target = path or AGENT_USAGE_FILE
    store = load_json(target, {})
    if not isinstance(store, dict):
        store = {}
    aid = str(agent or "custom_agent").strip().lower().replace(" ", "_") or "custom_agent"
    ts = float(now if now is not None else time.time())
    dk = day_key(ts)
    ag = store.setdefault(aid, {"name": AGENT_META.get(aid, (agent or aid, "🔌", (184, 140, 242)))[0], "days": {}})
    d = ag.setdefault("days", {}).setdefault(dk, {
        "tokens": 0, "cost": 0.0, "msgs": 0, "models": {}, "projects": {},
    })
    d["tokens"] = int(d.get("tokens", 0)) + tok
    d["cost"] = round(float(d.get("cost", 0.0)) + cst, 6)
    d["msgs"] = int(d.get("msgs", 0)) + 1
    mname = str(model or "").strip()
    if mname:
        mv = d.setdefault("models", {}).setdefault(mname, [0, 0.0, 0])
        mv[0] = int(mv[0]) + tok
        mv[1] = round(float(mv[1]) + cst, 6)
        mv[2] = int(mv[2]) + 1
    pname = str(project or title or "").strip()
    if pname:
        pv = d.setdefault("projects", {}).setdefault(pname[:40], [0, 0.0])
        pv[0] = int(pv[0]) + tok
        pv[1] = round(float(pv[1]) + cst, 6)
    save_json(target, store)
    return True


def load_webhook_usage(path=None):
    target = path or AGENT_USAGE_FILE
    raw = load_json(target, {})
    return raw if isinstance(raw, dict) else {}


def summarize_extra_days(days, range_key="r30", today=None):
    """按时间范围聚合 days dict（供 Gemini CLI / 外部 Agent 统一统计复用）。"""
    keys = _date_keys(range_key, set(days or {}), today=today)
    total_tok = total_in = total_out = total_cached = total_msgs = 0
    total_cost = 0.0
    models = {}
    projects = {}
    for k in keys:
        d = (days or {}).get(k)
        if not isinstance(d, dict):
            continue
        total_tok += int(d.get("tokens") or 0)
        total_cost += float(d.get("cost") or 0.0)
        total_in += int(d.get("in") or 0)
        total_out += int(d.get("out") or 0)
        total_cached += int(d.get("cached") or 0)
        total_msgs += int(d.get("msgs") or 0)
        for m, vals in (d.get("models") or {}).items():
            row = models.setdefault(str(m), [0, 0.0, 0])
            if isinstance(vals, (list, tuple)):
                if len(vals) >= 3:
                    row[0] += int(vals[0])
                    row[1] += float(vals[1])
                    row[2] += int(vals[2])
                elif len(vals) >= 2:
                    row[0] += int(vals[0])
                    row[2] += int(vals[1])
        for p, vals in (d.get("projects") or {}).items():
            row = projects.setdefault(str(p), [0, 0.0])
            if isinstance(vals, (list, tuple)) and len(vals) >= 2:
                row[0] += int(vals[0])
                row[1] += float(vals[1])
    return {
        "tokens": total_tok,
        "cost": total_cost,
        "in": total_in,
        "out": total_out,
        "cached": total_cached,
        "msgs": total_msgs,
        "models": sorted(
            [{"name": k, "tokens": v[0], "cost": v[1], "msgs": v[2]} for k, v in models.items()],
            key=lambda x: -x["tokens"],
        ),
        "projects": sorted(
            [{"name": k, "tokens": v[0], "cost": v[1]} for k, v in projects.items()],
            key=lambda x: -x["tokens"],
        ),
    }


# ---------------------------------------------------------------------------
# Gemini CLI 一键 Hook 配置 + 通用自助接入模板生成
# ---------------------------------------------------------------------------

_GEMINI_MARKER = "claude-pet"


def gemini_settings_path(home_dir=None):
    base = os.path.expanduser("~") if home_dir is None else str(home_dir)
    return os.path.join(base, ".gemini", "settings.json")


def gemini_hooks_status(home_dir=None):
    path = gemini_settings_path(home_dir)
    data = load_json(path, {})
    if not isinstance(data, dict):
        return {"installed": False, "path": path, "cli_found": bool(shutil.which("gemini"))}
    hooks = data.get("hooks") or {}
    installed = False
    if isinstance(hooks, dict):
        raw_txt = json.dumps(hooks, ensure_ascii=False)
        installed = _GEMINI_MARKER in raw_txt and "/agent/event" in raw_txt
    return {"installed": installed, "path": path, "cli_found": os.path.isdir(os.path.dirname(path)) or bool(shutil.which("gemini"))}


def install_gemini_hooks(port=47828, home_dir=None):
    """把 Gemini CLI 生命周期钩子安全合并到 ~/.gemini/settings.json，不覆盖用户原有配置。"""
    path = gemini_settings_path(home_dir)
    data = load_json(path, {})
    if not isinstance(data, dict):
        data = {}
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        hooks = {}
        data["hooks"] = hooks

    url = f"http://127.0.0.1:{int(port)}/agent/event"
    mapping = (
        ("BeforeAgent", "thinking"),
        ("BeforeTool",  "working"),
        ("AfterAgent",  "done"),
        ("Notification", "waiting"),
    )
    for event_name, state in mapping:
        entries = hooks.get(event_name)
        if not isinstance(entries, list):
            entries = []
        # 清理旧的 claude-pet 项再写入最新端口
        entries = [e for e in entries if _GEMINI_MARKER not in json.dumps(e, ensure_ascii=False)]
        import sys
        silence = ">nul 2>&1" if sys.platform.startswith("win") else ">/dev/null 2>&1 || true"
        cmd = (
            f'curl -sS -m 1 -X POST "{url}" '
            f'-H "Content-Type: application/json" '
            f'-d "{{\\"agent\\":\\"gemini_cli\\",\\"state\\":\\"{state}\\",\\"source\\":\\"claude-pet\\"}}" {silence}'
        )
        entries.append({
            "matcher": "*",
            "hooks": [{"name": "claude-pet", "type": "command", "command": cmd}],
        })
        hooks[event_name] = entries

    save_json(path, data)
    return True, path


def uninstall_gemini_hooks(home_dir=None):
    path = gemini_settings_path(home_dir)
    if not os.path.isfile(path):
        return True, path
    data = load_json(path, {})
    if not isinstance(data, dict):
        return True, path
    hooks = data.get("hooks")
    if isinstance(hooks, dict):
        for k in list(hooks):
            if isinstance(hooks[k], list):
                cleaned = [e for e in hooks[k] if _GEMINI_MARKER not in json.dumps(e, ensure_ascii=False)]
                if cleaned:
                    hooks[k] = cleaned
                else:
                    del hooks[k]
        save_json(path, data)
    return True, path


def build_agent_snippet(kind, port=47828):
    """生成对应 Agent 的极简自助接入配置 / 命令（带真实本地端口）。"""
    url = f"http://127.0.0.1:{int(port)}/agent/event"
    if kind == "gemini_cli":
        return json.dumps({
            "hooks": {
                "BeforeAgent": [{"matcher": "*", "hooks": [{"type": "command", "command": f'curl -s -X POST {url} -H "Content-Type: application/json" -d "{{\\"agent\\":\\"gemini_cli\\",\\"state\\":\\"thinking\\"}}"'}]}],
                "AfterAgent": [{"matcher": "*", "hooks": [{"type": "command", "command": f'curl -s -X POST {url} -H "Content-Type: application/json" -d "{{\\"agent\\":\\"gemini_cli\\",\\"state\\":\\"done\\"}}"'}]}],
            }
        }, ensure_ascii=False, indent=2)
    if kind == "cursor":
        return json.dumps({
            "version": 1,
            "hooks": {
                "beforeSubmitPrompt": [{"command": f'curl -s -X POST {url} -H "Content-Type: application/json" -d "{{\\"agent\\":\\"cursor\\",\\"state\\":\\"thinking\\"}}"'}],
                "afterFileEdit": [{"command": f'curl -s -X POST {url} -H "Content-Type: application/json" -d "{{\\"agent\\":\\"cursor\\",\\"state\\":\\"working\\"}}"'}],
                "stop": [{"command": f'curl -s -X POST {url} -H "Content-Type: application/json" -d "{{\\"agent\\":\\"cursor\\",\\"state\\":\\"done\\"}}"'}],
            }
        }, ensure_ascii=False, indent=2)
    if kind == "opencode":
        return (
            f'# 在 OpenCode 插件或脚本中调用（状态：thinking / working / waiting / done / failed）：\n'
            f'curl -s -X POST {url} -H "Content-Type: application/json" \\\n'
            f'  -d \'{{"agent":"opencode","state":"working","title":"正在写代码"}}\''
        )
    if kind == "windsurf":
        return (
            f'# Windsurf / Cline / Aider 任意钩子或任务结束后执行：\n'
            f'curl -s -X POST {url} -H "Content-Type: application/json" \\\n'
            f'  -d \'{{"agent":"windsurf","state":"done","title":"任务已完成"}}\''
        )
    if kind == "cli":
        return (
            f'# 任意终端 / 脚本一行驱动 Hanaki（也支持附加 --tokens / --cost 记入统一统计）：\n'
            f'claude-pet-cli agent my_agent working "正在跑测试"\n'
            f'claude-pet-cli agent my_agent done "编译通过"'
        )
    # webhook
    return (
        f'POST {url}\n'
        f'Content-Type: application/json\n\n'
        f'{{\n'
        f'  "agent": "my_agent",\n'
        f'  "state": "working",   // thinking | working | waiting | done | failed | idle\n'
        f'  "title": "任务标题",\n'
        f'  "tokens": 12000,      // 可选：自动并入跨平台统一统计\n'
        f'  "cost": 0.15,         // 可选：估算美元费用\n'
        f'  "model": "gpt-5"\n'
        f'}}'
    )
