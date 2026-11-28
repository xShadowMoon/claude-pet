# -*- coding: utf-8 -*-
"""Claude：额度还是 usage.UsageHub 去拿（令牌 → 命令行兜底那一套，行为不变），这里只把它换成统一的样子。"""

from . import Provider, register


class ClaudeProvider(Provider):
    kind = "claude"
    icon = "✳"
    panel = "claude"

    def __init__(self, hub, pid="claude", name="Claude"):
        super().__init__(pid, name)
        self.hub = hub
        hub.quota_changed.connect(self.changed.emit)

    def snapshot(self, now):
        hub = self.hub
        q = hub.quota or {}
        wins = []
        for key in ("five_hour", "seven_day", "seven_day_opus", "seven_day_sonnet"):
            w = hub.window(key, now)                       # 太旧的这里已经是 None 了
            if not w:
                continue
            wins.append({"key": key, "label": w.get("label") or key, "used": float(w["used"]),
                         "resets_at": w.get("resets_at"), "unit": "%",
                         "detail": "已重置，等刷新" if w.get("after_reset") else ""})
        if wins and hub.quota_fresh():
            for m in q.get("money") or []:
                limit = float(m.get("limit") or 0)
                if limit > 0:
                    wins.append({"key": m.get("key") or "money", "label": m.get("label") or "附加额度",
                                 "balance": float(m.get("remaining") or 0), "unit": "USD",
                                 "frac": float(m.get("remaining") or 0) / limit, "resets_at": m.get("resets_at")})
        fetched = q.get("fetched_at")
        if wins:
            return wins, fetched, "", ""
        note = hub.hud_note()
        if note == "需要登录" or hub.error_kind in ("login", "none"):
            kind = "login"
        elif note == "登录过期" or hub.error_kind == "expired":
            kind = "expired"
        elif hub.error_kind in ("net", "rate", "server"):
            kind = hub.error_kind
        elif q.get("windows"):
            kind = "stale"
        else:
            kind = "wait"
        return [], fetched, kind, hub.stale_note() or hub.quota_error

    def refresh(self, force=False):
        self.hub.refresh_quota(force=force)

    def stop(self):
        try:
            self.hub.quota_changed.disconnect(self.changed.emit)
        except (RuntimeError, TypeError):
            pass


@register("claude")
def make(ctx, conf):
    if ctx.hub is None:
        return None
    return ClaudeProvider(ctx.hub, conf.get("id", "claude"), conf.get("name") or "Claude")
