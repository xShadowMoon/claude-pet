# -*- coding: utf-8 -*-
"""DeepSeek：问 GET https://api.deepseek.com/user/balance 拿余额。

密钥在设置里粘贴，存在 Windows 凭据管理器（拿不到就存 data/，data/ 不进 git），不写日志、不显示明文。
余额低于设置的提醒线时提醒一次，回到线上再掉下去才会再提醒。
"""

from . import PollingProvider, ProviderError, http_json, register

BALANCE_URL = "https://api.deepseek.com/user/balance"
SECRET_NAME = "deepseek_api_key"
DEFAULT_LOW = 10.0


def parse_balance(data):
    """接口返回 -> 窗口列表，每种货币一个：余额、赠送、充值。"""
    if not isinstance(data, dict):
        raise ProviderError("parse", "接口返回的东西看不懂")
    infos = data.get("balance_infos")
    if not isinstance(infos, list):
        raise ProviderError("parse", "接口返回里没有余额")
    wins = []
    for info in infos:
        if not isinstance(info, dict):
            continue
        cur = str(info.get("currency") or "").upper() or "CNY"
        try:
            total = float(info.get("total_balance") or 0)
            granted = float(info.get("granted_balance") or 0)
            topped = float(info.get("topped_up_balance") or 0)
        except (TypeError, ValueError):
            continue
        wins.append({"key": "balance_" + cur.lower(), "label": f"余额（{cur}）", "balance": total,
                     "unit": cur, "granted": granted, "topped_up": topped,
                     "available": bool(data.get("is_available", True))})
    if not wins:
        raise ProviderError("parse", "接口返回里没有余额")
    return wins


class DeepSeekProvider(PollingProvider):
    kind = "deepseek"
    icon = "◆"
    panel = "providers"
    INTERVAL_S = 600

    def __init__(self, secrets, pid="deepseek", name="DeepSeek", low=DEFAULT_LOW, opener=None):
        super().__init__(pid, name)
        self.secrets = secrets
        self.low = float(low)
        self.opener = opener
        self._warned = set()

    def fetch(self):
        key = self.secrets.get(SECRET_NAME) if self.secrets is not None else None
        if not key:
            raise ProviderError("nokey", "在面板的“其它额度”里粘贴 DeepSeek 的 API 密钥")
        data = http_json(BALANCE_URL, {"Authorization": "Bearer " + key}, opener=self.opener)
        wins = parse_balance(data)
        for w in wins:
            w["frac"] = self._frac(w["balance"])
            parts = [f"赠送 {w['granted']:.2f}", f"充值 {w['topped_up']:.2f}"]
            if not w["available"]:
                parts.append("余额不足，接口暂时不能用")
            w["detail"] = " · ".join(parts)
        return wins

    def _frac(self, balance):
        """余额没有"满"的说法：按提醒线的 5 倍当满格，低于提醒线就是红的。"""
        if self.low <= 0:
            return 1.0 if balance > 0 else 0.0
        return max(0.0, min(1.0, balance / (self.low * 5)))

    def set_low(self, low):
        self.low = max(0.0, float(low))
        with self._lock:
            for w in self.windows:
                w["frac"] = self._frac(w["balance"])
        self._warned.clear()
        self.changed.emit()

    def _after(self, wins, err):
        for w in wins or []:
            key = w["key"]
            if self.low > 0 and w["balance"] < self.low:
                if key not in self._warned:
                    self._warned.add(key)
                    self.alert.emit(f"DeepSeek 余额只剩 {w['balance']:.2f} {w['unit']} 了，低于你设的 {self.low:g}")
            else:
                self._warned.discard(key)


@register("deepseek")
def make(ctx, conf):
    low = DEFAULT_LOW
    if ctx.settings is not None:
        try:
            low = float(ctx.settings.value("deepseek_low", DEFAULT_LOW))
        except (TypeError, ValueError):
            pass
    return DeepSeekProvider(ctx.secrets, conf.get("id", "deepseek"), conf.get("name") or "DeepSeek", low)
