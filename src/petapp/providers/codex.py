# -*- coding: utf-8 -*-
"""Codex：额度还是 codex.CodexMonitor 去拿（本机记录 + 账户接口，行为不变），这里只换成统一的样子。"""

from . import Provider, register


class CodexProvider(Provider):
    kind = "codex"
    icon = "◎"
    panel = "codex"

    def __init__(self, monitor, pid="codex", name="Codex"):
        super().__init__(pid, name)
        self.monitor = monitor
        monitor.quota_changed.connect(self.changed.emit)
        monitor.status_changed.connect(self.changed.emit)

    def snapshot(self, now):
        mon = self.monitor
        q = mon.quota or {}
        if not getattr(mon, "enabled", True):
            return [], q.get("fetched_at"), "off", "Codex 没开"
        wins, old = [], False
        for key in ("five_hour", "seven_day"):
            w = mon.window(key)
            if not w:
                continue
            if w.get("stale") or w.get("expired"):
                old = True                                  # 过时或者过了重置时间的不显示
                continue
            wins.append({"key": key, "label": w.get("label") or key, "used": float(w["used"]),
                         "resets_at": w.get("resets_at"), "unit": "%"})
        if wins:
            return wins, q.get("fetched_at"), "", ""
        err = mon.quota_error or ""
        if "登录" in err or "login" in err.lower():
            kind = "login"
        elif old:
            kind = "stale"
        elif err:
            kind = "server"
        else:
            kind = "wait"
        return [], q.get("fetched_at"), kind, err

    def refresh(self, force=False):
        self.monitor.refresh_quota(force=force)

    def stop(self):
        for sig in (self.monitor.quota_changed, self.monitor.status_changed):
            try:
                sig.disconnect(self.changed.emit)
            except (RuntimeError, TypeError):
                pass


@register("codex")
def make(ctx, conf):
    if ctx.codex is None:
        return None
    return CodexProvider(ctx.codex, conf.get("id", "codex"), conf.get("name") or "Codex")
