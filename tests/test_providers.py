# -*- coding: utf-8 -*-
"""验证额度来源插件：统一的状态格式、Claude / Codex 包装不改行为、DeepSeek 余额和密钥、自定义接口。"""

import io
import json
import time
import unittest
import urllib.error
from unittest import mock

from PySide6.QtCore import QObject, Signal

from petapp import providers as P
from petapp.providers import custom, deepseek
from petapp.secret_store import MemoryStore, SecretStore


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener_for(payload=None, code=None, seen=None):
    def opener(req, timeout=0):
        if seen is not None:
            seen.append(req)
        if code:
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, None)
        return Resp(json.dumps(payload).encode("utf-8"))
    return opener


class FakeSettings:
    def __init__(self, **kw):
        self.d = dict(kw)

    def value(self, key, default=None, type=None):
        return self.d.get(key, default)

    def setValue(self, key, val):
        self.d[key] = val


class FakeHub(QObject):
    quota_changed = Signal()

    def __init__(self, quota=None, fresh=True, error_kind="", note=""):
        super().__init__()
        self.quota = quota
        self._fresh = fresh
        self.error_kind = error_kind
        self.quota_error = "x" if error_kind else ""
        self._note = note

    def window(self, key, now=None):
        if not self._fresh:
            return None
        for w in (self.quota or {}).get("windows", []):
            if w["key"] == key:
                return dict(w)
        return None

    def quota_fresh(self):
        return self._fresh

    def hud_note(self):
        return self._note

    def stale_note(self):
        return "" if self._fresh else "旧数字不显示了"

    def refresh_quota(self, force=False):
        self.refreshed = force


class FakeCodex(QObject):
    quota_changed = Signal()
    status_changed = Signal()

    def __init__(self, wins, error="", enabled=True):
        super().__init__()
        self.wins = {w["key"]: w for w in wins}
        self.quota = {"fetched_at": time.time(), "windows": wins} if wins else None
        self.quota_error = error
        self.enabled = enabled

    def window(self, key):
        return self.wins.get(key)


DS_OK = {"is_available": True, "balance_infos": [
    {"currency": "CNY", "total_balance": "110.00", "granted_balance": "10.00", "topped_up_balance": "100.00"},
    {"currency": "USD", "total_balance": "3.50", "granted_balance": "0.00", "topped_up_balance": "3.50"}]}


class ProviderTests(unittest.TestCase):
    def secrets(self):
        return SecretStore(primary=False, fallback=MemoryStore())

    def test_registry_and_default_order(self):
        self.assertTrue({"claude", "codex", "deepseek", "custom"} <= set(P.REGISTRY))
        conf = P.provider_configs(FakeSettings())
        self.assertEqual([c["id"] for c in conf], ["claude", "codex"])
        s = FakeSettings(providers=json.dumps([{"id": "deepseek", "kind": "deepseek"},
                                               {"id": "x", "kind": "nope"}]))
        self.assertEqual([c["id"] for c in P.provider_configs(s)], ["claude", "codex", "deepseek"])
        ctx = P.Context(hub=FakeHub(), codex=FakeCodex([]), settings=s, secrets=self.secrets())
        built = P.build(ctx)
        self.assertEqual(list(built), ["claude", "codex", "deepseek"])

    def test_claude_wraps_hub(self):
        now = time.time()
        hub = FakeHub({"fetched_at": now - 60, "windows": [
            {"key": "five_hour", "label": "5 小时", "used": 40.0, "resets_at": now + 3600},
            {"key": "seven_day", "label": "本周", "used": 62.0, "resets_at": now + 86400}],
            "money": [{"key": "extra", "label": "附加额度", "limit": 50, "remaining": 20}]})
        st = P.REGISTRY["claude"](P.Context(hub=hub), {"id": "claude"}).state(now)
        self.assertTrue(st["ok"])
        self.assertEqual([w["key"] for w in st["windows"]], ["five_hour", "seven_day", "extra"])
        self.assertAlmostEqual(st["windows"][0]["frac"], 0.6)
        self.assertEqual(st["windows"][1]["level"], "warn")
        self.assertEqual(P.win_value_text(st["windows"][2]), "$20.00")
        self.assertEqual(st["panel"], "claude")

    def test_claude_unavailable_is_grey_with_reason(self):
        for kw, reason in (({"fresh": False, "error_kind": "none", "note": "需要登录"}, "需要登录"),
                           ({"fresh": False, "error_kind": "expired", "note": "登录过期"}, "登录过期"),
                           ({"fresh": False, "error_kind": "net", "note": "额度拿不到"}, "网络问题")):
            hub = FakeHub({"fetched_at": time.time() - 5 * 86400,
                           "windows": [{"key": "five_hour", "used": 40.0}]}, **kw)
            st = P.REGISTRY["claude"](P.Context(hub=hub), {"id": "claude"}).state()
            self.assertEqual(st["windows"], [])                # 不拿旧数字冒充
            self.assertEqual(st["error"], reason)

    def test_codex_wraps_monitor_and_hides_stale(self):
        now = time.time()
        mon = FakeCodex([{"key": "five_hour", "label": "5 小时", "used": 30.0, "resets_at": now + 100},
                         {"key": "seven_day", "label": "本周", "used": 90.0, "stale": True}])
        st = P.REGISTRY["codex"](P.Context(codex=mon), {"id": "codex"}).state(now)
        self.assertEqual([w["key"] for w in st["windows"]], ["five_hour"])
        mon = FakeCodex([{"key": "five_hour", "used": 30.0, "expired": True}])
        st = P.REGISTRY["codex"](P.Context(codex=mon), {"id": "codex"}).state(now)
        self.assertEqual((st["windows"], st["error"]), ([], "数据太旧"))
        st = P.REGISTRY["codex"](P.Context(codex=FakeCodex([], enabled=False)), {"id": "codex"}).state(now)
        self.assertEqual(st["error"], "没开")

    def test_deepseek_balance(self):
        sec = self.secrets()
        sec.set(deepseek.SECRET_NAME, "sk-test-123")
        seen = []
        p = deepseek.DeepSeekProvider(sec, low=10, opener=opener_for(DS_OK, seen=seen))
        p.poll_once()
        self.assertEqual(seen[0].full_url, "https://api.deepseek.com/user/balance")
        self.assertEqual(seen[0].get_header("Authorization"), "Bearer sk-test-123")
        st = p.state()
        self.assertTrue(st["ok"])
        cny, usd = st["windows"]
        self.assertEqual((cny["balance"], cny["unit"], cny["granted"], cny["topped_up"]), (110.0, "CNY", 10.0, 100.0))
        self.assertIn("赠送 10.00", cny["detail"])
        self.assertEqual(P.win_value_text(cny), "¥110.00")
        self.assertEqual(cny["level"], "good")
        self.assertEqual(usd["level"], "bad")                   # 3.5 < 提醒线 10

    def test_deepseek_prefers_nonzero_currency_and_hides_zero(self):
        sec = self.secrets()
        sec.set(deepseek.SECRET_NAME, "sk-test")
        # USD 为 0、CNY 有 11.40：只展示人民币，且不为 0 余额美元发低额提醒
        payload = {"is_available": True, "balance_infos": [
            {"currency": "USD", "total_balance": "0.00", "granted_balance": "0.00", "topped_up_balance": "0.00"},
            {"currency": "CNY", "total_balance": "11.40", "granted_balance": "0.00", "topped_up_balance": "11.40"},
        ]}
        p = deepseek.DeepSeekProvider(sec, low=10, opener=opener_for(payload))
        alerts = []
        p.alert.connect(alerts.append)
        p.poll_once()
        wins = p.state()["windows"]
        self.assertEqual(len(wins), 1)
        self.assertEqual(wins[0]["unit"], "CNY")
        self.assertEqual(wins[0]["label"], "余额")
        self.assertEqual(wins[0]["detail"], "")
        self.assertEqual(P.win_value_text(wins[0]), "¥11.40")
        self.assertEqual(alerts, [])

        # 全是 0 时仍保留展示，且人民币排在最前
        all_zero = {"is_available": False, "balance_infos": [
            {"currency": "USD", "total_balance": "0.00", "granted_balance": "0.00", "topped_up_balance": "0.00"},
            {"currency": "CNY", "total_balance": "0.00", "granted_balance": "0.00", "topped_up_balance": "0.00"},
        ]}
        wins_z = deepseek.parse_balance(all_zero)
        self.assertEqual([w["unit"] for w in wins_z], ["CNY", "USD"])

    def test_deepseek_low_balance_alert_once(self):
        sec = self.secrets()
        sec.set(deepseek.SECRET_NAME, "k")
        payload = {"is_available": True, "balance_infos": [
            {"currency": "CNY", "total_balance": "5", "granted_balance": "0", "topped_up_balance": "5"}]}
        p = deepseek.DeepSeekProvider(sec, low=10, opener=opener_for(payload))
        said = []
        p.alert.connect(said.append)
        p.poll_once()
        p.poll_once()
        self.assertEqual(len(said), 1)
        self.assertIn("5.00", said[0])
        payload["balance_infos"][0]["total_balance"] = "50"
        p.poll_once()
        payload["balance_infos"][0]["total_balance"] = "4"
        p.poll_once()
        self.assertEqual(len(said), 2)                          # 回到线上再掉下去，才再提醒

    def test_deepseek_errors(self):
        p = deepseek.DeepSeekProvider(self.secrets(), opener=opener_for(DS_OK))
        p.poll_once()
        self.assertEqual(p.state()["error"], "还没填密钥")
        sec = self.secrets()
        sec.set(deepseek.SECRET_NAME, "sk-wrong")
        p = deepseek.DeepSeekProvider(sec, opener=opener_for(code=401))
        p.poll_once()
        st = p.state()
        self.assertEqual(st["error"], "密钥不对")
        self.assertNotIn("sk-wrong", json.dumps(st, ensure_ascii=False))   # 密钥不出现在状态里
        # 有过数据后断网：半小时内还显示，过了就变灰
        p = deepseek.DeepSeekProvider(sec, opener=opener_for(DS_OK))
        p.poll_once(now=1000.0)
        p.opener = opener_for(code=500)
        p.poll_once(now=1100.0)
        self.assertTrue(p.state(now=1200.0)["ok"])
        st = p.state(now=1000.0 + 31 * 60)
        self.assertEqual((st["ok"], st["error"]), (False, "接口出错"))

    def test_custom_provider(self):
        sec = self.secrets()
        sec.set_json("custom_c1", {"url": "https://example.test/api/me",
                                   "headers": custom.parse_headers("Authorization: Bearer abc\nX-Org: 7")})
        payload = {"data": {"balance": "12.5", "items": [{"left": 70}]}}
        seen = []
        p = custom.CustomProvider("c1", "我的接口", sec, path="data.balance", unit="USD",
                                  opener=opener_for(payload, seen=seen))
        p.poll_once()
        self.assertEqual(seen[0].get_header("X-org"), "7")
        st = p.state()
        self.assertEqual(st["windows"][0]["balance"], 12.5)
        self.assertEqual(P.win_value_text(st["windows"][0]), "$12.50")
        p = custom.CustomProvider("c1", "x", sec, path="data.items[0].left", mode="remaining",
                                  opener=opener_for(payload))
        p.poll_once()
        self.assertEqual(p.state()["windows"][0]["used"], 30.0)
        p = custom.CustomProvider("c1", "x", sec, path="data.nope", opener=opener_for(payload))
        p.poll_once()
        self.assertEqual(p.state()["error"], "读不出数字")
        p = custom.CustomProvider("c2", "x", sec, path="a")
        p.poll_once()
        self.assertEqual(p.state()["error"], "还没填密钥")

    def test_json_path(self):
        d = {"a": {"b": [1, {"c": "2,000.5"}]}}
        self.assertEqual(custom.json_path(d, "a.b.1.c"), "2,000.5")
        self.assertEqual(custom.to_number(custom.json_path(d, "a.b[1].c")), 2000.5)
        with self.assertRaises(P.ProviderError):
            custom.json_path(d, "a.x")

    def test_broken_plugin_does_not_crash(self):
        class Bad(P.Provider):
            def snapshot(self, now):
                raise RuntimeError("boom")
        st = Bad("bad", "坏的").state()
        self.assertEqual((st["ok"], st["error"]), (False, "接口出错"))

    def test_antigravity_registered_and_custom_post_with_presets(self):
        self.assertIn("antigravity", P.REGISTRY)
        self.assertTrue(any(k == "openrouter" for k, _, _ in custom.PRESETS))
        sec = self.secrets()
        sec.set_json("custom_p1", {"url": "https://example.test/query",
                                   "headers": {"X-Key": "k1"}, "body": '{"scope":"quota"}'})
        seen = []
        payload = {"quota": {"used": 35, "reset": 2000000000}}
        p = custom.CustomProvider("p1", "POST接口", sec, path="quota.used", mode="used",
                                  reset_path="quota.reset", method="POST",
                                  opener=opener_for(payload, seen=seen))
        p.poll_once(now=1000.0)
        self.assertEqual(seen[0].get_method(), "POST")
        self.assertEqual(seen[0].data, b'{"scope":"quota"}')
        st = p.state(now=1000.0)
        self.assertTrue(st["ok"])
        self.assertEqual(st["windows"][0]["used"], 35.0)
        self.assertEqual(st["windows"][0]["resets_at"], 2000000000.0)

    def test_universal_quota_alerts_and_backoff_and_reset_schedule(self):
        state = {"used": 50.0, "code": None, "reset": 1060.0}

        class Demo(P.PollingProvider):
            INTERVAL_S = 300
            RETRY_S = 60

            def fetch(self):
                if state["code"]:
                    raise P.ProviderError("rate", "429", retry_after=150)
                return [{"key": "five", "label": "5 小时", "used": state["used"], "resets_at": state["reset"], "unit": "%"}]

        p = Demo("demo", "演示")
        alerts = []
        p.alert.connect(alerts.append)
        # 1. 首次建立基准（50% 剩余），不弹窗；重置在 1060s -> 下次轮询提前到 1080s
        due = p.poll_once(now=1000.0)
        self.assertEqual(due, 1080.0)
        self.assertEqual(alerts, [])
        # 2. 跌破 20% 提醒一次，继续低不重复
        state["used"] = 85.0
        state["reset"] = 2000.0
        p.poll_once(now=1100.0)
        p.poll_once(now=1200.0)
        self.assertEqual(len(alerts), 1)
        self.assertIn("15%", alerts[0])
        # 3. 回满 100% 触发回满提醒（不再重复触发普通恢复）
        state["used"] = 0.0
        p.poll_once(now=1300.0)
        self.assertEqual(len(alerts), 2)
        self.assertIn("回满", alerts[1])
        # 4. 429 限流遵守 retry_after 并指数退避
        state["code"] = 429
        due = p.poll_once(now=1400.0)
        self.assertGreaterEqual(due, 1400.0 + 300.0)

    def test_claude_and_codex_stop_disconnects_signals(self):
        hub = FakeHub()
        cp = P.REGISTRY["claude"](P.Context(hub=hub), {"id": "claude"})
        hits = []
        cp.changed.connect(lambda: hits.append(1))
        hub.quota_changed.emit()
        self.assertEqual(len(hits), 1)
        cp.stop()
        hub.quota_changed.emit()
        self.assertEqual(len(hits), 1)

        mon = FakeCodex([])
        xp = P.REGISTRY["codex"](P.Context(codex=mon), {"id": "codex"})
        xhits = []
        xp.changed.connect(lambda: xhits.append(1))
        mon.quota_changed.emit()
        self.assertEqual(len(xhits), 1)
        xp.stop()
        mon.quota_changed.emit()
        self.assertEqual(len(xhits), 1)

    def test_proxy_helpers(self):
        from petapp import common
        old = common.get_proxy()
        try:
            self.assertEqual(common.normalize_proxy("127.0.0.1:7890"), "http://127.0.0.1:7890")
            self.assertEqual(common.set_proxy("http://127.0.0.1:7890"), "http://127.0.0.1:7890")
            self.assertEqual(common.get_proxy(), "http://127.0.0.1:7890")
            self.assertTrue(callable(common.make_url_opener()))
            self.assertTrue(callable(common.make_direct_opener()))
        finally:
            common.set_proxy(old)


class SecretStoreTests(unittest.TestCase):
    def test_falls_back_to_file_store(self):
        class Broken:
            def set(self, *a):
                raise OSError("no cred manager")

            def get(self, name):
                return None

            def remove(self, name):
                pass
        fb = MemoryStore()
        st = SecretStore(primary=Broken(), fallback=fb)
        self.assertEqual(st.set("k", "v"), "file")
        self.assertEqual(st.get("k"), "v")
        st.remove("k")
        self.assertIsNone(st.get("k"))

    def test_primary_preferred_and_file_copy_removed(self):
        prim, fb = MemoryStore(), MemoryStore()
        fb.set("k", "old")
        st = SecretStore(primary=prim, fallback=fb)
        self.assertEqual(st.set("k", "new"), "cred")
        self.assertIsNone(fb.get("k"))
        self.assertEqual(st.get("k"), "new")

    def test_file_store_path_in_data(self):
        from petapp import secret_store
        import tempfile
        import os
        with tempfile.TemporaryDirectory() as d:
            fs = secret_store._FileStore(os.path.join(d, "secrets.json"))
            fs.set("a", "b")
            self.assertEqual(fs.get("a"), "b")


if __name__ == "__main__":
    unittest.main()
