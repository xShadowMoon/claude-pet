# -*- coding: utf-8 -*-
"""GitHub Copilot 实时额度提供方：自动读取本机 Copilot 凭据（或用户手动粘贴 GitHub Token）。

数据来源：
1. 优先读用户在本机安全存储中手动填写的 Token（copilot_token）；
2. 自动零配置扫描本机 GitHub Copilot 凭据文件（apps.json / hosts.json）；
3. 兜底尝试 `gh auth token`（2 秒超时，Windows 静默无黑窗）。
接口：`GET https://api.github.com/copilot_internal/user`，解析 Premium Requests / Chat 剩余额度与重置日期。
"""

import json
import os
import shutil
import subprocess
import sys

from ..common import parse_iso
from . import PollingProvider, ProviderError, QuotaAlertTracker, clean_api_key, http_json, register

COPILOT_USER_URL = "https://api.github.com/copilot_internal/user"
SECRET_NAME = "copilot_token"


def _candidate_token_files(home_dir=None, local_appdata=None):
    home = os.path.expanduser("~") if home_dir is None else str(home_dir)
    la = os.environ.get("LOCALAPPDATA") if local_appdata is None else str(local_appdata)
    paths = []
    if la:
        for fname in ("apps.json", "hosts.json"):
            paths.append(os.path.join(la, "github-copilot", fname))
    for fname in ("apps.json", "hosts.json"):
        paths.append(os.path.join(home, ".config", "github-copilot", fname))
    return paths


def _extract_oauth_from_file(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            data = json.load(f)
    except Exception:
        return ""
    if not isinstance(data, dict):
        return ""
    # 优先 github.com 条目
    for k, v in data.items():
        if "github.com" in str(k).lower() and isinstance(v, dict):
            tok = clean_api_key(v.get("oauth_token") or v.get("token") or "")
            if tok:
                return tok
    for v in data.values():
        if isinstance(v, dict):
            tok = clean_api_key(v.get("oauth_token") or v.get("token") or "")
            if tok:
                return tok
    return ""


def _gh_cli_token():
    if not shutil.which("gh"):
        return ""
    kw = {"capture_output": True, "text": True, "timeout": 2}
    if sys.platform.startswith("win"):
        kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    try:
        r = subprocess.run(["gh", "auth", "token"], **kw)
        if r.returncode == 0:
            return clean_api_key(r.stdout)
    except Exception:
        pass
    return ""


def discover_copilot_token(secrets=None, home_dir=None, local_appdata=None, allow_gh=True):
    """按优先级查找可用 GitHub Token，返回 (token, source_label)。"""
    if secrets is not None:
        saved = clean_api_key(secrets.get(SECRET_NAME) or "")
        if saved:
            return saved, "已保存 Token"
    for p in _candidate_token_files(home_dir=home_dir, local_appdata=local_appdata):
        if os.path.isfile(p):
            tok = _extract_oauth_from_file(p)
            if tok:
                return tok, f"自动读取 {os.path.basename(p)}"
    if allow_gh:
        tok = _gh_cli_token()
        if tok:
            return tok, "自动读取 gh CLI"
    return "", ""


def _copilot_headers(token):
    return {
        "Authorization": f"token {token}",
        "Accept": "application/json",
        "Editor-Version": "vscode/1.99.0",
        "Editor-Plugin-Version": "copilot-chat/0.26.0",
        "User-Agent": "GitHubCopilotChat/0.26.0",
        "X-GitHub-Api-Version": "2025-04-01",
    }


def parse_copilot_user(data):
    """解析 /copilot_internal/user 返回的额度快照 -> (windows, plan_text)。"""
    if not isinstance(data, dict):
        raise ProviderError("parse", "Copilot 返回格式异常")
    plan = str(data.get("copilot_plan") or data.get("sku") or "").strip()
    reset_ts = parse_iso(data.get("quota_reset_date_utc") or data.get("quota_reset_date"))
    snaps = data.get("quota_snapshots")
    if not isinstance(snaps, dict):
        snaps = {}

    wins = []
    specs = (
        ("premium_interactions", "高级请求"),
        ("chat", "Chat"),
        ("completions", "补全"),
    )
    for key, label in specs:
        item = snaps.get(key)
        if not isinstance(item, dict):
            continue
        if item.get("unlimited"):
            if key == "premium_interactions" and not wins:
                wins.append({
                    "key": key,
                    "label": label,
                    "used": 0.0,
                    "resets_at": reset_ts,
                    "detail": f"{plan} · 无限额".strip(" ·"),
                })
            continue
        pct_rem = item.get("percent_remaining")
        ent = item.get("entitlement")
        rem = item.get("remaining")
        if pct_rem is None and ent and rem is not None:
            try:
                pct_rem = 100.0 * float(rem) / float(ent)
            except (TypeError, ValueError, ZeroDivisionError):
                pct_rem = None
        if pct_rem is None:
            continue
        try:
            rem_f = max(0.0, min(100.0, float(pct_rem)))
        except (TypeError, ValueError):
            continue
        bits = []
        if rem is not None and ent:
            try:
                bits.append(f"剩 {int(round(float(rem)))}/{int(round(float(ent)))}")
            except (TypeError, ValueError):
                pass
        if plan:
            bits.append(plan)
        wins.append({
            "key": key,
            "label": label,
            "used": round(100.0 - rem_f, 1),
            "resets_at": reset_ts,
            "detail": " · ".join(bits),
        })

    # 若账号全是 unlimited，给一个清晰状态窗口避免显示成报错
    if not wins and (plan or snaps):
        wins.append({
            "key": "copilot_plan",
            "label": "订阅",
            "used": 0.0,
            "resets_at": reset_ts,
            "detail": f"{plan or 'Copilot'} · 无限额",
        })
    if not wins:
        raise ProviderError("parse", "未读到 Copilot 额度快照")
    return wins, plan


def test_copilot_token(raw_token, opener=None):
    tok = clean_api_key(raw_token)
    if not tok:
        raise ProviderError("nokey", "请先登录本机 Copilot 或粘贴 GitHub Token")
    data = http_json(COPILOT_USER_URL, _copilot_headers(tok), opener=opener)
    wins, _ = parse_copilot_user(data)
    return wins


class CopilotProvider(PollingProvider):
    kind = "copilot"
    icon = "⌘"
    panel = "providers"
    INTERVAL_S = 600

    def __init__(self, secrets, settings=None, pid="copilot", name="Copilot", opener=None):
        super().__init__(pid, name)
        self.secrets = secrets
        self.opener = opener
        self.last_source = ""
        self.account_plan = ""
        self._alerts = QuotaAlertTracker()
        if settings is not None:
            self.apply_alert_settings(settings)

    def apply_alert_settings(self, settings):
        if settings is None:
            return
        try:
            low = float(settings.value("quota_alert_low_pct", 20.0))
        except (TypeError, ValueError):
            low = 20.0
        raw_r = settings.value("quota_refill_alerts", True)
        refill = raw_r.lower() in ("1", "true", "yes") if isinstance(raw_r, str) else bool(raw_r)
        self._alerts.configure(low_pct=low, refill_alerts=refill)

    def fetch(self):
        tok, src = discover_copilot_token(self.secrets)
        self.last_source = src
        if not tok:
            raise ProviderError("login", "未检测到本机 Copilot 登录，可在配置中粘贴 GitHub Token")
        data = http_json(COPILOT_USER_URL, _copilot_headers(tok), opener=self.opener)
        wins, plan = parse_copilot_user(data)
        self.account_plan = plan
        return wins

    def _after(self, wins, err):
        if wins:
            for msg in self._alerts.evaluate(self.name, wins):
                self.alert.emit(msg)


@register("copilot")
def make(ctx, conf):
    return CopilotProvider(ctx.secrets, ctx.settings, conf.get("id", "copilot"), conf.get("name") or "Copilot")
