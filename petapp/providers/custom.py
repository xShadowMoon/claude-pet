# -*- coding: utf-8 -*-
"""自定义接口：填一个网址、几行请求头和一个 JSON 路径（比如 data.balance），就能把那个数字放到额度条上。

网址和请求头里常有密钥，所以整份接口设置存在密钥库里（凭据管理器 / data/），设置里只记名字、路径和单位。
"""

import re

from . import PollingProvider, ProviderError, http_json, register

MODES = {"balance": "余额", "used": "已用百分比", "remaining": "剩余百分比"}


def json_path(data, path):
    """按 "data.balance"、"data.items[0].left"、"data.items.0.left" 取值；取不到抛 ProviderError。"""
    cur = data
    parts = [p for p in re.split(r"\.|\[(\d+)\]", str(path or "").strip()) if p not in (None, "")]
    if not parts:
        raise ProviderError("parse", "JSON 路径是空的")
    for part in parts:
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                raise ProviderError("parse", f"JSON 路径里的 {part} 找不到")
        elif isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            raise ProviderError("parse", f"JSON 路径里的 {part} 找不到")
    return cur


def to_number(value):
    if isinstance(value, bool):
        raise ProviderError("parse", "路径指到的不是数字")
    try:
        return float(str(value).replace(",", "").strip().lstrip("$¥￥"))
    except (TypeError, ValueError):
        raise ProviderError("parse", "路径指到的不是数字")


def parse_headers(text):
    """"名字: 值" 一行一个 -> dict。"""
    out = {}
    for line in str(text or "").splitlines():
        name, sep, val = line.partition(":")
        if sep and name.strip():
            out[name.strip()] = val.strip()
    return out


class CustomProvider(PollingProvider):
    kind = "custom"
    icon = "▣"
    panel = "providers"

    def __init__(self, pid, name, secrets, path="", unit="", mode="balance", reset_path="",
                 full=0.0, opener=None):
        super().__init__(pid, name)
        self.secrets = secrets
        self.path = path
        self.unit = unit
        self.mode = mode if mode in MODES else "balance"
        self.reset_path = reset_path
        self.full = float(full or 0)
        self.opener = opener

    def endpoint(self):
        conf = self.secrets.get_json("custom_" + self.pid, {}) if self.secrets is not None else {}
        return (conf or {}).get("url") or "", (conf or {}).get("headers") or {}

    def fetch(self):
        url, headers = self.endpoint()
        if not url:
            raise ProviderError("nokey", "还没填接口网址")
        if not url.lower().startswith(("https://", "http://")):
            raise ProviderError("parse", "网址要以 https:// 开头")
        data = http_json(url, headers, opener=self.opener)
        val = to_number(json_path(data, self.path))
        win = {"key": "value", "label": {"balance": "余额", "used": "已用", "remaining": "剩余"}[self.mode],
               "unit": self.unit}
        if self.mode == "used":
            win["used"] = max(0.0, min(100.0, val))
            win["unit"] = "%"
        elif self.mode == "remaining":
            win["used"] = max(0.0, min(100.0, 100.0 - val))
            win["unit"] = "%"
        else:
            win["balance"] = val
            win["frac"] = max(0.0, min(1.0, val / self.full)) if self.full > 0 else (1.0 if val > 0 else 0.0)
        if self.reset_path:
            try:
                from ..common import parse_iso
                raw = json_path(data, self.reset_path)
                win["resets_at"] = float(raw) if isinstance(raw, (int, float)) else parse_iso(str(raw))
                if win["resets_at"] and win["resets_at"] > 1e11:
                    win["resets_at"] /= 1000.0
            except ProviderError:
                pass
        return [win]


@register("custom")
def make(ctx, conf):
    return CustomProvider(conf["id"], conf.get("name") or "自定义", ctx.secrets, conf.get("path", ""),
                          conf.get("unit", ""), conf.get("mode", "balance"), conf.get("reset_path", ""),
                          conf.get("full", 0))
