# -*- coding: utf-8 -*-
"""Antigravity / Gemini 额度提供方：本机 CLI/桌面端 RPC 优先，可选 Google OAuth 后台兜底。"""

from .. import antigravity as ag
from . import PollingProvider, ProviderError, register

SECRET_NAME = "antigravity_oauth"
MODES = {
    "auto": "自动（本机 CLI 优先，关闭后走 Google 账号）",
    "rpc": "仅本机 Antigravity CLI / 桌面端",
    "oauth": "仅 Google 账号直连",
}


class AntigravityProvider(PollingProvider):
    kind = "antigravity"
    icon = "✦"
    panel = "providers"
    INTERVAL_S = 300
    RETRY_S = 90

    def __init__(self, secrets, pid="antigravity", name="Gemini (AG)", mode="auto",
                 rpc_probe=None, oauth_fetch=None):
        super().__init__(pid, name)
        self.secrets = secrets
        self.mode = mode if mode in MODES else "auto"
        self.rpc_probe = rpc_probe or ag.probe_local_rpc
        self.oauth_fetch = oauth_fetch or ag.fetch_oauth_quota
        self.last_source = ""
        self.account_email = ""
        self.account_plan = ""

    def set_mode(self, mode):
        if mode in MODES and mode != self.mode:
            self.mode = mode
            self.refresh(force=True)

    def has_oauth(self):
        return bool(self._load_oauth())

    def _load_oauth(self):
        if self.secrets is None:
            return None
        cred = self.secrets.get_json(SECRET_NAME)
        return cred if isinstance(cred, dict) and cred.get("access_token") else None

    def _save_oauth(self, cred):
        if self.secrets is not None and isinstance(cred, dict):
            self.secrets.set_json(SECRET_NAME, cred)

    def _apply_meta(self, snap):
        self.last_source = snap.get("source_label") or ""
        if snap.get("email"):
            self.account_email = snap["email"]
        if snap.get("plan"):
            self.account_plan = snap["plan"]
        wins = [dict(w) for w in (snap.get("windows") or [])]
        if wins and self.last_source:
            first = wins[0]
            if not first.get("detail"):
                first["detail"] = self.last_source
        return wins

    @staticmethod
    def _wrap_err(err):
        kind = err.kind
        if kind == "forbidden":
            kind = "server"
        return ProviderError(kind, err.text, retry_after=getattr(err, "retry_after", None))

    def fetch(self):
        cred = self._load_oauth()
        rpc_err = None

        if self.mode in ("auto", "rpc"):
            try:
                snap = self.rpc_probe()
                return self._apply_meta(snap)
            except ag.AntigravityError as err:
                rpc_err = err
                if self.mode == "rpc":
                    raise self._wrap_err(err)

        if self.mode in ("auto", "oauth"):
            if cred is None:
                if rpc_err is not None:
                    raise ProviderError(
                        "offline",
                        "未检测到运行中的 Antigravity CLI；打开 agy 或在面板连接 Google 账号即可查看",
                    )
                raise ProviderError("login", "在面板的“其它额度”里连接 Google 账号")
            try:
                snap = self.oauth_fetch(cred, on_renew=self._save_oauth)
                return self._apply_meta(snap)
            except ag.AntigravityError as err:
                raise self._wrap_err(err)

        raise ProviderError("offline", "未配置可用的 Antigravity 额度来源")


@register("antigravity")
def make(ctx, conf):
    mode = conf.get("mode") or (ctx.settings.value("antigravity_mode", "auto") if ctx.settings is not None else "auto")
    p = AntigravityProvider(
        ctx.secrets,
        conf.get("id", "antigravity"),
        conf.get("name") or "Gemini (AG)",
        mode=str(mode or "auto"),
    )
    if ctx.settings is not None:
        p.apply_alert_settings(ctx.settings)
    return p
