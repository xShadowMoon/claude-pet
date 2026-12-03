# -*- coding: utf-8 -*-
"""跨平台统一用量汇总：合并 Claude、Codex 与多设备同步记录，驱动统一统计面板与顶部额度栏。

纯数据聚合模块（无 Qt 依赖），便于单元测试与离线计算。
"""

import datetime
import time

from .common import PROVIDER_RGB, provider_rgb

MODEL_COLORS = (
    (224, 126, 92),   # Claude coral
    (76, 184, 176),   # Codex teal
    (94, 154, 248),   # Sky blue
    (168, 130, 244),  # Violet
    (238, 176, 72),   # Amber
    (84, 196, 136),   # Emerald
    (236, 118, 162),  # Rose
    (132, 162, 198),  # Slate
)

TOOL_META = {
    "claude": ("Claude", "✳", PROVIDER_RGB["claude"]),
    "codex": ("Codex", "◎", PROVIDER_RGB["codex"]),
    "sync_claude": ("Claude (同步)", "✳", (236, 152, 120)),
    "sync_codex": ("Codex (同步)", "◎", (112, 206, 198)),
}


def _date_keys_for(range_key, all_dates, today=None):
    today = today or datetime.date.today()
    if range_key == "r1":
        return [today.isoformat()]
    if range_key == "r7":
        return [(today - datetime.timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    if range_key == "r30":
        return [(today - datetime.timedelta(days=i)).isoformat() for i in range(29, -1, -1)]
    if range_key == "rmonth":
        return [today.replace(day=i).isoformat() for i in range(1, today.day + 1)]
    # rall
    if not all_dates:
        return [today.isoformat()]
    try:
        first = datetime.date.fromisoformat(min(all_dates))
    except ValueError:
        first = today
    span = max(1, (today - first).days + 1)
    return [(first + datetime.timedelta(days=i)).isoformat() for i in range(span)]


def _extract_sync_days(sync_store):
    """从 SyncStore 提取远端设备按天汇总（不阻塞主线程）。"""
    if sync_store is None:
        return {}, {}, []
    devices_meta = []
    claude_days = {}
    codex_days = {}
    now = time.time()
    try:
        lock = getattr(sync_store, "lock", None)
        if lock is not None:
            lock.acquire()
        try:
            raw_devs = dict(getattr(sync_store, "devices", {}) or {})
        finally:
            if lock is not None:
                lock.release()
    except Exception:
        return {}, {}, []

    for did, dev in raw_devs.items():
        if not isinstance(dev, dict):
            continue
        name = str(dev.get("name") or did[:8])
        last_seen = float(dev.get("last_seen") or 0)
        online = (now - last_seen) < 15 * 60 if last_seen else False
        dev_days_c = dev.get("days") or {}
        dev_days_x = dev.get("codex") or {}
        devices_meta.append({
            "id": did,
            "name": name,
            "online": online,
            "days": dev_days_c,
            "codex": dev_days_x,
        })
        for day, d in dev_days_c.items():
            if not isinstance(d, dict):
                continue
            inp = int(d.get("in", 0))
            out_t = int(d.get("out", 0))
            cr = int(d.get("cr", 0))
            cw = int(d.get("cw", 0))
            tok = inp + out_t + cr + cw
            cost = float(d.get("cost", 0.0))
            cur = claude_days.setdefault(day, {"tokens": 0, "cost": 0.0, "in": 0, "out": 0, "cr": 0, "cw": 0,
                                               "msgs": 0, "models": {}, "projects": {}})
            cur["tokens"] += tok
            cur["cost"] += cost
            cur["in"] += inp
            cur["out"] += out_t
            cur["cr"] += cr
            cur["cw"] += cw
            cur["msgs"] += int(d.get("msgs", 0))
            for m, vals in (d.get("models") or {}).items():
                mv = cur["models"].setdefault(m, [0.0, 0, 0])
                if isinstance(vals, (list, tuple)) and len(vals) >= 2:
                    mv[0] += float(vals[0])
                    mv[1] += int(vals[1])
                    if len(vals) >= 3:
                        mv[2] += int(vals[2])
            for pr, vals in (d.get("projects") or {}).items():
                pv = cur["projects"].setdefault(pr, [0.0, 0])
                if isinstance(vals, (list, tuple)) and len(vals) >= 2:
                    pv[0] += float(vals[0])
                    pv[1] += int(vals[1])
        for day, vals in dev_days_x.items():
            if isinstance(vals, (list, tuple)) and len(vals) >= 4:
                inp, out_t, cached, reason = int(vals[0]), int(vals[1]), int(vals[2]), int(vals[3])
                tok = inp + out_t
                cur = codex_days.setdefault(day, {"tokens": 0, "in": 0, "out": 0, "cached": 0, "reasoning": 0,
                                                  "msgs": 0, "models": {}})
                cur["tokens"] += tok
                cur["in"] += inp
                cur["out"] += out_t
                cur["cached"] += cached
                cur["reasoning"] += reason
    return claude_days, codex_days, devices_meta


def _fallback_days_from_summary(snap, is_codex=False):
    """兼容旧 snapshot（无 days 字段时，从 rall/r30/activity 重建日级序列）。"""
    out = {}
    if not isinstance(snap, dict):
        return out
    for rk in ("rall", "r30", "r7", "r1"):
        sec = snap.get(rk)
        if not isinstance(sec, dict):
            continue
        for row in sec.get("series") or []:
            if is_codex and len(row) >= 2:
                d, tok = row[0], int(row[1] or 0)
                if tok > 0 and d not in out:
                    out[d] = {"tokens": tok, "in": 0, "out": 0, "cached": 0, "reasoning": 0, "msgs": 0, "models": {}}
            elif not is_codex and len(row) >= 3:
                d, cost, tok = row[0], float(row[1] or 0.0), int(row[2] or 0)
                if (tok > 0 or cost > 0) and d not in out:
                    out[d] = {"tokens": tok, "cost": cost, "in": 0, "out": 0, "cr": 0, "cw": 0, "msgs": 0, "models": {}}
    return out


def _compute_streaks(day_tokens_map, today):
    cur = 0
    best = 0
    run = 0
    prev = None
    active_371 = 0
    for i in range(370, -1, -1):
        d = (today - datetime.timedelta(days=i)).isoformat()
        if day_tokens_map.get(d, 0) > 0:
            active_371 += 1
    for i in range(0, 371):
        d = (today - datetime.timedelta(days=i)).isoformat()
        if day_tokens_map.get(d, 0) > 0:
            cur += 1
        elif i == 0:
            continue
        else:
            break
    for k in sorted(day_tokens_map):
        if day_tokens_map[k] <= 0:
            run = 0
            continue
        try:
            dt = datetime.date.fromisoformat(k)
        except ValueError:
            continue
        if prev is not None and (dt - prev).days == 1:
            run += 1
        else:
            run = 1
        prev = dt
        if run > best:
            best = run
    return cur, max(best, cur), active_371


def build_unified_stats(claude_local=None, codex_local=None, sync_store=None,
                        range_key="r30", trend_days=30, today=None):
    """汇总全部平台的历史用量，输出统一看板数据结构。"""
    today = today or datetime.date.today()
    c_snap = claude_local if isinstance(claude_local, dict) else {}
    x_snap = codex_local if isinstance(codex_local, dict) else {}
    ready = bool(c_snap.get("ready") or x_snap.get("ready") or sync_store is not None)

    c_days = dict(c_snap.get("days") or _fallback_days_from_summary(c_snap, is_codex=False))
    x_days = dict(x_snap.get("days") or _fallback_days_from_summary(x_snap, is_codex=True))
    sc_days, sx_days, remote_devs = _extract_sync_days(sync_store)

    all_dates = set(c_days) | set(x_days) | set(sc_days) | set(sx_days)
    keys = _date_keys_for(range_key, all_dates, today=today)
    key_set = set(keys)

    # --- 1. 选定时间范围的 Claude / Codex / 同步汇总 ---
    c_sec = c_snap.get(range_key) or (c_snap.get("today") if range_key == "r1" else None) or {}
    x_sec = x_snap.get(range_key) or {}

    c_tok = int(c_sec.get("tokens") or 0)
    c_cost = float(c_sec.get("cost") or 0.0)
    c_in = int(c_sec.get("in") or 0)
    c_out = int(c_sec.get("out") or 0)
    c_cr = int(c_sec.get("cr") or 0)
    c_cw = int(c_sec.get("cw") or 0)
    c_msgs = int(c_sec.get("msgs") or 0)
    c_nsess = int(c_sec.get("nsessions") or 0)

    # 若 snapshot 没给 rmonth/rall 但有 days，按 days 兜底
    if not c_sec and c_days:
        for k in keys:
            d = c_days.get(k)
            if d:
                c_tok += int(d.get("tokens", 0))
                c_cost += float(d.get("cost", 0.0))
                c_in += int(d.get("in", 0))
                c_out += int(d.get("out", 0))
                c_cr += int(d.get("cr", 0))
                c_cw += int(d.get("cw", 0))
                c_msgs += int(d.get("msgs", 0))

    # 同步过来的远端 Claude
    sc_tok = sc_in = sc_out = sc_cr = sc_cw = sc_msgs = 0
    sc_cost = 0.0
    for k in keys:
        d = sc_days.get(k)
        if d:
            sc_tok += int(d["tokens"])
            sc_cost += float(d["cost"])
            sc_in += int(d["in"])
            sc_out += int(d["out"])
            sc_cr += int(d["cr"])
            sc_cw += int(d["cw"])
            sc_msgs += int(d["msgs"])

    x_tok = int(x_sec.get("tokens") or 0)
    x_in = int(x_sec.get("in") or 0)
    x_out = int(x_sec.get("out") or 0)
    x_cached = int(x_sec.get("cached") or 0)
    x_reason = int(x_sec.get("reasoning") or 0)
    x_msgs = int(x_sec.get("msgs") or 0)
    x_nsess = int(x_sec.get("nsessions") or 0)
    if not x_sec and x_days:
        for k in keys:
            d = x_days.get(k)
            if d:
                x_tok += int(d.get("tokens", 0))
                x_in += int(d.get("in", 0))
                x_out += int(d.get("out", 0))
                x_cached += int(d.get("cached", 0))
                x_reason += int(d.get("reasoning", 0))
                x_msgs += int(d.get("msgs", 0))

    sx_tok = sx_in = sx_out = sx_cached = sx_reason = 0
    for k in keys:
        d = sx_days.get(k)
        if d:
            sx_tok += int(d["tokens"])
            sx_in += int(d["in"])
            sx_out += int(d["out"])
            sx_cached += int(d["cached"])
            sx_reason += int(d["reasoning"])

    claude_total_tok = c_tok + sc_tok
    claude_total_cost = c_cost + sc_cost
    claude_in = c_in + sc_in
    claude_out = c_out + sc_out
    claude_cr = c_cr + sc_cr
    claude_cw = c_cw + sc_cw
    claude_msgs = c_msgs + sc_msgs

    codex_total_tok = x_tok + sx_tok
    codex_in = x_in + sx_in
    codex_out = x_out + sx_out
    codex_cached = x_cached + sx_cached
    codex_reason = x_reason + sx_reason

    grand_tokens = claude_total_tok + codex_total_tok
    grand_cost = claude_total_cost
    grand_msgs = claude_msgs + x_msgs
    grand_nsess = c_nsess + x_nsess

    # 缓存命中率：Claude (cr / (in+cr+cw)) + Codex (cached / in)
    prompt_total = (claude_in + claude_cr + claude_cw) + codex_in
    cached_total = claude_cr + codex_cached
    cache_hit = (cached_total / prompt_total) if prompt_total > 0 else None

    # --- 2. 按平台分布 ---
    tools = []
    if claude_total_tok > 0 or claude_total_cost > 0:
        c_prompt = claude_in + claude_cr + claude_cw
        tools.append({
            "id": "claude",
            "name": "Claude",
            "icon": "✳",
            "color": PROVIDER_RGB["claude"],
            "tokens": claude_total_tok,
            "cost": claude_total_cost,
            "share": claude_total_tok / grand_tokens if grand_tokens > 0 else 0.0,
            "msgs": claude_msgs,
            "in": claude_in,
            "out": claude_out,
            "cr": claude_cr,
            "cw": claude_cw,
            "reasoning": 0,
            "cache_hit": (claude_cr / c_prompt) if c_prompt > 0 else None,
        })
    if codex_total_tok > 0:
        tools.append({
            "id": "codex",
            "name": "Codex",
            "icon": "◎",
            "color": PROVIDER_RGB["codex"],
            "tokens": codex_total_tok,
            "cost": 0.0,
            "share": codex_total_tok / grand_tokens if grand_tokens > 0 else 0.0,
            "msgs": x_msgs,
            "in": max(0, codex_in - codex_cached),
            "out": codex_out,
            "cr": codex_cached,
            "cw": 0,
            "reasoning": codex_reason,
            "cache_hit": (codex_cached / codex_in) if codex_in > 0 else None,
        })
    tools.sort(key=lambda r: -r["tokens"])

    # --- 3. 按模型分布（跨平台合并） ---
    model_map = {}  # name -> {tool, tokens, cost, msgs}
    for row in c_sec.get("models") or []:
        if len(row) >= 4:
            name, cost, tok, msgs = str(row[0]), float(row[1]), int(row[2]), int(row[3])
            m = model_map.setdefault(name, {"tool": "claude", "tokens": 0, "cost": 0.0, "msgs": 0})
            m["tokens"] += tok
            m["cost"] += cost
            m["msgs"] += msgs
    for k in keys:
        d = sc_days.get(k)
        if not d:
            continue
        for name, vals in (d.get("models") or {}).items():
            m = model_map.setdefault(str(name), {"tool": "claude", "tokens": 0, "cost": 0.0, "msgs": 0})
            m["cost"] += float(vals[0])
            m["tokens"] += int(vals[1])
            m["msgs"] += int(vals[2])
    for row in x_sec.get("models") or []:
        if len(row) >= 3:
            name, tok, msgs = str(row[0]), int(row[1]), int(row[2])
            m = model_map.setdefault(name, {"tool": "codex", "tokens": 0, "cost": 0.0, "msgs": 0})
            m["tokens"] += tok
            m["msgs"] += msgs

    models = []
    for idx, (name, info) in enumerate(sorted(model_map.items(), key=lambda kv: -kv[1]["tokens"])):
        col = provider_rgb(info["tool"]) if idx < 2 else MODEL_COLORS[idx % len(MODEL_COLORS)]
        models.append({
            "name": name,
            "tool": info["tool"],
            "color": col,
            "tokens": info["tokens"],
            "cost": info["cost"],
            "msgs": info["msgs"],
            "share": info["tokens"] / grand_tokens if grand_tokens > 0 else 0.0,
        })

    # --- 4. 按项目分布 ---
    proj_map = {}
    for row in c_sec.get("projects") or []:
        if len(row) >= 3:
            name, cost, tok = str(row[0]), float(row[1]), int(row[2])
            p = proj_map.setdefault(name, [0, 0.0])
            p[0] += tok
            p[1] += cost
    for k in keys:
        d = sc_days.get(k)
        if not d:
            continue
        for name, vals in (d.get("projects") or {}).items():
            p = proj_map.setdefault(str(name), [0, 0.0])
            p[1] += float(vals[0])
            p[0] += int(vals[1])
    projects = []
    proj_total = sum(v[0] for v in proj_map.values()) or grand_tokens or 1
    for name, (tok, cost) in sorted(proj_map.items(), key=lambda kv: -kv[1][0])[:8]:
        projects.append({"name": name, "tokens": tok, "cost": cost, "share": tok / proj_total})

    # --- 5. 按设备分布 ---
    devices = []
    local_tok = c_tok + x_tok
    if local_tok > 0 or c_cost > 0 or not remote_devs:
        devices.append({"name": "本机", "is_local": True, "online": True, "tokens": local_tok, "cost": c_cost})
    for rd in remote_devs:
        dtok = 0
        dcost = 0.0
        for k in keys:
            dc = (rd["days"] or {}).get(k)
            if isinstance(dc, dict):
                dtok += int(dc.get("in", 0)) + int(dc.get("out", 0)) + int(dc.get("cr", 0)) + int(dc.get("cw", 0))
                dcost += float(dc.get("cost", 0.0))
            dx = (rd["codex"] or {}).get(k)
            if isinstance(dx, (list, tuple)) and len(dx) >= 2:
                dtok += int(dx[0]) + int(dx[1])
        devices.append({"name": rd["name"], "is_local": False, "online": rd["online"], "tokens": dtok, "cost": dcost})
    dev_total = sum(d["tokens"] for d in devices) or 1
    for d in devices:
        d["share"] = d["tokens"] / dev_total
    devices.sort(key=lambda d: (-d["tokens"], not d["is_local"]))

    # --- 6. 最耗能会话（跨 Claude & Codex） ---
    sessions = []
    for row in c_sec.get("sessions") or []:
        if len(row) >= 4:
            sessions.append({
                "id": str(row[0]), "provider": "claude", "icon": "✳",
                "title": str(row[1]), "cost": float(row[2]), "tokens": int(row[3]), "msgs": 0,
            })
    for row in x_sec.get("sessions") or []:
        if len(row) >= 4:
            sessions.append({
                "id": str(row[0]), "provider": "codex", "icon": "◎",
                "title": str(row[1]), "cost": 0.0, "tokens": int(row[2]), "msgs": int(row[3]),
            })
    sessions.sort(key=lambda s: -s["tokens"])
    sessions = sessions[:8]

    # --- 7. 一年 371 天活跃热力图（Tokens & Cost，跨平台合并） ---
    merged_day_tok = {}
    merged_day_cost = {}
    for d in all_dates:
        ct = int((c_days.get(d) or {}).get("tokens", 0)) + int((sc_days.get(d) or {}).get("tokens", 0))
        xt = int((x_days.get(d) or {}).get("tokens", 0)) + int((sx_days.get(d) or {}).get("tokens", 0))
        cc = float((c_days.get(d) or {}).get("cost", 0.0)) + float((sc_days.get(d) or {}).get("cost", 0.0))
        merged_day_tok[d] = ct + xt
        merged_day_cost[d] = cc

    act_days = []
    for i in range(370, -1, -1):
        d = (today - datetime.timedelta(days=i)).isoformat()
        ct = int((c_days.get(d) or {}).get("tokens", 0)) + int((sc_days.get(d) or {}).get("tokens", 0))
        xt = int((x_days.get(d) or {}).get("tokens", 0)) + int((sx_days.get(d) or {}).get("tokens", 0))
        cc = float((c_days.get(d) or {}).get("cost", 0.0)) + float((sc_days.get(d) or {}).get("cost", 0.0))
        act_days.append([d, ct + xt, cc, ct, xt])

    streak, best_streak, active_days = _compute_streaks(merged_day_tok, today)

    # 峰值日（选定范围内优先；若为空用全部）
    peak_date, peak_tok, peak_cost = "", 0, 0.0
    scan_dates = [k for k in keys if merged_day_tok.get(k, 0) > 0] or list(merged_day_tok)
    for d in scan_dates:
        t = merged_day_tok.get(d, 0)
        if t > peak_tok:
            peak_tok = t
            peak_date = d
            peak_cost = merged_day_cost.get(d, 0.0)

    active_in_range = sum(1 for k in keys if merged_day_tok.get(k, 0) > 0)
    avg_daily = (grand_tokens / active_in_range) if active_in_range > 0 else 0.0
    top_model = (models[0]["name"], models[0]["tokens"], models[0]["share"]) if models else ("—", 0, 0.0)

    # --- 8. 堆叠趋势数据（按天：按平台 & 按模型） ---
    if trend_days and trend_days > 0:
        t_keys = [(today - datetime.timedelta(days=i)).isoformat() for i in range(trend_days - 1, -1, -1)]
    else:
        t_keys = _date_keys_for("rall", all_dates, today=today)[-180:]

    daily_series = []
    for d in t_keys:
        c_d = c_days.get(d) or {}
        sc_d = sc_days.get(d) or {}
        x_d = x_days.get(d) or {}
        sx_d = sx_days.get(d) or {}
        ct = int(c_d.get("tokens", 0)) + int(sc_d.get("tokens", 0))
        cc = float(c_d.get("cost", 0.0)) + float(sc_d.get("cost", 0.0))
        xt = int(x_d.get("tokens", 0)) + int(sx_d.get("tokens", 0))
        by_tool = {}
        if ct > 0 or cc > 0:
            by_tool["claude"] = [ct, cc]
        if xt > 0:
            by_tool["codex"] = [xt, 0.0]
        by_model = {}
        for src in (c_d, sc_d):
            for m, vals in (src.get("models") or {}).items():
                row = by_model.setdefault(str(m), [0, 0.0])
                row[1] += float(vals[0])
                row[0] += int(vals[1])
        for src in (x_d, sx_d):
            for m, vals in (src.get("models") or {}).items():
                row = by_model.setdefault(str(m), [0, 0.0])
                row[0] += int(vals[0])
        daily_series.append({
            "date": d,
            "tokens": ct + xt,
            "cost": cc,
            "by_tool": by_tool,
            "by_model": by_model,
        })

    # --- 9. 今日 / 本月快捷合计（供顶部额度栏 & 总览卡片） ---
    today_str = today.isoformat()
    today_tok = merged_day_tok.get(today_str, 0)
    today_cost = merged_day_cost.get(today_str, 0.0)
    if today_tok == 0 and today_cost == 0.0:
        r1c = c_snap.get("r1") or c_snap.get("today") or {}
        r1x = x_snap.get("r1") or {}
        today_tok = int(r1c.get("tokens", 0)) + int(r1x.get("tokens", 0))
        today_cost = float(r1c.get("cost", 0.0))

    month_prefix = today.strftime("%Y-%m-")
    month_tok = sum(t for d, t in merged_day_tok.items() if d.startswith(month_prefix))
    month_cost = sum(c for d, c in merged_day_cost.items() if d.startswith(month_prefix))
    if month_tok == 0 and month_cost == 0.0:
        rmc = c_snap.get("rmonth") or {}
        rmx = x_snap.get("rmonth") or {}
        month_tok = int(rmc.get("tokens", 0)) + int(rmx.get("tokens", 0))
        month_cost = float(rmc.get("cost", 0.0))

    # --- 10. 今日小时堆叠 ---
    c_hours = (c_snap.get("r1") or {}).get("hours") or [0.0] * 24
    c_htok = (c_snap.get("r1") or {}).get("htok") or [0] * 24
    x_htok = (x_snap.get("r1") or {}).get("hours") or [0] * 24
    hourly = []
    for h in range(24):
        ct = int(c_htok[h]) if h < len(c_htok) else 0
        cc = float(c_hours[h]) if h < len(c_hours) else 0.0
        xt = int(x_htok[h]) if h < len(x_htok) else 0
        bt = {}
        if ct > 0 or cc > 0:
            bt["claude"] = [ct, cc]
        if xt > 0:
            bt["codex"] = [xt, 0.0]
        hourly.append({"hour": h, "tokens": ct + xt, "cost": cc, "by_tool": bt})

    return {
        "ready": ready,
        "range_key": range_key,
        "kpis": {
            "tokens": grand_tokens,
            "cost": grand_cost,
            "in": claude_in + max(0, codex_in - codex_cached),
            "out": claude_out + codex_out,
            "cr": cached_total,
            "cw": claude_cw,
            "reasoning": codex_reason,
            "msgs": grand_msgs,
            "nsessions": grand_nsess,
            "cache_hit": cache_hit,
            "active_days": active_days,
            "active_in_range": active_in_range,
            "streak": streak,
            "best_streak": best_streak,
            "peak_day": (peak_date, peak_tok, peak_cost),
            "top_model": top_model,
            "avg_daily": avg_daily,
        },
        "tools": tools,
        "models": models,
        "projects": projects,
        "devices": devices,
        "sessions": sessions,
        "activity": {
            "days": act_days,
            "active": active_days,
            "streak": streak,
            "best": best_streak,
        },
        "daily_series": daily_series,
        "hourly": hourly,
        "today_totals": (today_tok, today_cost),
        "month_totals": (month_tok, month_cost),
    }
