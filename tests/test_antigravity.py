# -*- coding: utf-8 -*-
"""验证 Antigravity / Gemini 额度采集：进程发现、hub 描述符校验、分组额度解析、RPC 与 OAuth 兜底。"""

import io
import json
import os
import tempfile
import time
import unittest
import urllib.error

from petapp import antigravity as ag
from petapp import providers as P
from petapp.providers.antigravity import AntigravityProvider, SECRET_NAME
from petapp.secret_store import MemoryStore, SecretStore


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(url, code, body=None, headers=None):
    raw = json.dumps(body).encode("utf-8") if body is not None else b""
    return urllib.error.HTTPError(url, code, "err", headers or {}, io.BytesIO(raw))


SAMPLE_SUMMARY = {
    "summary": {
        "groups": [
            {
                "displayName": "Claude & GPT Models",
                "buckets": [
                    {"window": "weekly", "remainingFraction": 0.65, "resetTime": "2026-12-05T00:00:00Z"},
                    {"window": "5-hour", "remainingFraction": 0.40, "resetTime": "2026-11-28T20:00:00Z"},
                ],
            },
            {
                "displayName": "Gemini Models",
                "buckets": [
                    {"bucketId": "session", "remaining": {"remainingFraction": 0.80}, "resetTime": "2026-11-28T19:00:00Z"},
                    {"bucketId": "weekly", "remaining": {"case": "remainingFraction", "value": 0.55}, "resetTime": 1796428800000},
                    {"bucketId": "disabled-5h", "window": "5-hour", "disabled": True, "remainingFraction": 0.0},
                ],
            },
        ]
    }
}


class ParseTests(unittest.TestCase):
    def test_parse_quota_summary_orders_groups_and_skips_disabled(self):
        wins = ag.parse_quota_summary(SAMPLE_SUMMARY)
        self.assertEqual([w["label"] for w in wins], [
            "Gemini 5 小时", "Gemini 本周", "Claude/GPT 5 小时", "Claude/GPT 本周"
        ])
        self.assertAlmostEqual(wins[0]["used"], 20.0)
        self.assertAlmostEqual(wins[1]["used"], 45.0)
        self.assertAlmostEqual(wins[2]["used"], 60.0)
        self.assertEqual(wins[1]["resets_at"], 1796428800.0)
        self.assertIsNotNone(wins[0]["resets_at"])

    def test_parse_quota_summary_drops_raw_english_description(self):
        payload = {
            "summary": {
                "groups": [
                    {
                        "displayName": "Gemini Models",
                        "buckets": [
                            {
                                "window": "5-hour",
                                "remainingFraction": 0.4,
                                "description": "You have used some of your 5-hour limit, it will fully refresh in 2 hours.",
                            },
                            {
                                "window": "weekly",
                                "remainingFraction": 0.0,
                                "description": "You have hit your weekly limit.",
                            },
                        ],
                    }
                ]
            }
        }
        wins = ag.parse_quota_summary(payload)
        self.assertEqual(wins[0]["detail"], "")
        self.assertEqual(wins[1]["detail"], "已达上限")

    def test_collapse_model_pools_takes_tightest_bottleneck(self):
        avail = {
            "models": {
                "gemini-2.5-pro": {"displayName": "Gemini 2.5 Pro", "quotaInfo": {"remainingFraction": 0.3, "resetTime": "2026-11-28T20:00:00Z"}},
                "gemini-3-pro": {"displayName": "Gemini 3 Pro", "quotaInfo": {"remainingFraction": 0.7, "resetTime": "2026-11-28T21:00:00Z"}},
                "gemini-2.5-flash": {"displayName": "Gemini 2.5 Flash", "quotaInfo": {"remainingFraction": 0.9, "resetTime": "2026-11-28T22:00:00Z"}},
                "claude-sonnet": {"displayName": "Claude Sonnet", "quotaInfo": {"remainingFraction": 0.5}},
            }
        }
        models = ag.models_from_available(avail)
        wins = ag.collapse_model_pools(models)
        self.assertEqual([w["label"] for w in wins], ["Gemini Pro", "Gemini Flash", "Claude/GPT"])
        self.assertAlmostEqual(wins[0]["used"], 70.0)
        self.assertAlmostEqual(wins[1]["used"], 10.0)
        self.assertAlmostEqual(wins[2]["used"], 50.0)


class ProcessDiscoveryTests(unittest.TestCase):
    def test_classify_process_and_hub_descriptor(self):
        self.assertEqual(
            ag.classify_process(r'"C:\Users\me\AppData\Local\Antigravity\language_server_win.exe" --app_data_dir antigravity --csrf_token abc'),
            "app",
        )
        self.assertEqual(
            ag.classify_process(r'"C:\Program Files\Antigravity\agy.exe" language_server'),
            "cli",
        )
        self.assertEqual(
            ag.classify_process("/usr/local/bin/antigravity-cli serve"),
            "cli",
        )
        self.assertEqual(
            ag.classify_process(r"C:\Antigravity\extensions\antigravity\bin\language_server.exe --csrf_token tok"),
            "ide",
        )
        self.assertIsNone(ag.classify_process("/opt/imagytool/bin/legacy-agent"))

        # Plain CLI does not require csrf_token, hub mode CLI does
        plain_cli = ag.parse_process_entry(101, "C:\\bin\\agy.exe language_server --hub-port 51234")
        self.assertEqual(plain_cli["kind"], "cli")
        self.assertEqual(plain_cli["hub_port"], 51234)
        self.assertIsNone(ag.parse_process_entry(102, "C:\\bin\\agy.exe --hub"))

        # Desktop hub descriptor validation
        valid_token = "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4"
        with tempfile.TemporaryDirectory() as tmp:
            daemon = os.path.join(tmp, ".gemini", "antigravity", "daemon")
            os.makedirs(daemon)
            with open(os.path.join(daemon, "hub_43210.json"), "w", encoding="utf-8") as fh:
                json.dump({"pid": 999, "httpPort": 43210, "csrfToken": valid_token}, fh)
            # Mismatched port file should be ignored
            with open(os.path.join(daemon, "hub_43211.json"), "w", encoding="utf-8") as fh:
                json.dump({"pid": 998, "httpPort": 11111, "csrfToken": valid_token}, fh)
            hubs = ag.read_desktop_hubs(tmp)
            self.assertEqual(list(hubs.keys()), [999])
            entry = ag.parse_process_entry(
                999,
                r"C:\Antigravity\language_server.exe --app_data_dir antigravity --read_host_bridge_token_from_stdin",
                desktop_hubs=hubs,
            )
            self.assertEqual(entry["desktop_rpc_port"], 43210)
            self.assertEqual(entry["csrf_token"], valid_token)
            # Ownership check: port must be in listen_ports
            self.assertEqual(ag.endpoint_candidates(entry, [12345]), [])
            self.assertEqual(ag.endpoint_candidates(entry, [43210])[0]["port"], 43210)

    def test_probe_local_rpc_success_and_offline(self):
        with self.assertRaises(ag.AntigravityError) as ctx:
            ag.probe_local_rpc(detect_fn=lambda home_dir=None: [])
        self.assertEqual(ctx.exception.kind, "offline")

        def fake_rpc(ep, method, payload=None):
            if method == "RetrieveUserQuotaSummary":
                return SAMPLE_SUMMARY
            if method == "GetUserStatus":
                return {"userStatus": {"email": "User@Example.com", "userTier": {"name": "Google AI Pro"}}}
            raise AssertionError(method)

        snap = ag.probe_local_rpc(
            detect_fn=lambda home_dir=None: [{"pid": 10, "kind": "cli", "csrf_token": "", "hub_port": 50001}],
            ports_fn=lambda pid, loopback_only=True: [50001],
            rpc_fn=fake_rpc,
        )
        self.assertEqual(snap["source"], "rpc")
        self.assertEqual(snap["email"], "user@example.com")
        self.assertEqual(snap["plan"], "Google AI Pro")
        self.assertEqual(len(snap["windows"]), 4)


class OAuthFetchTests(unittest.TestCase):
    def test_oauth_refreshes_and_prefers_daily_summary(self):
        calls = []
        renewed = []

        def opener(req, timeout=0):
            calls.append(req.full_url)
            if req.full_url == ag.TOKEN_URL:
                return Resp(json.dumps({"access_token": "fresh-tok", "expires_in": 3600}).encode())
            if req.full_url.endswith(":loadCodeAssist"):
                return Resp(json.dumps({"cloudaicompanionProject": "proj-1", "paidTier": {"name": "AI Pro"}}).encode())
            if req.full_url == ag.API_DAILY_BASE_URL + "/v1internal:retrieveUserQuotaSummary":
                self.assertEqual(req.get_header("Authorization"), "Bearer fresh-tok")
                return Resp(json.dumps(SAMPLE_SUMMARY).encode())
            raise AssertionError("unexpected url: " + req.full_url)

        cred = {"access_token": "old", "refresh_token": "ref-1", "expires_at": 10.0,
                "client_id": "test-cid.apps.googleusercontent.com", "client_secret": "test-sec",
                "email": "me@gmail.com"}
        snap = ag.fetch_oauth_quota(cred, on_renew=renewed.append, opener=opener, now=100.0)
        self.assertEqual(snap["source"], "oauth")
        self.assertEqual(snap["plan"], "AI Pro")
        self.assertEqual(len(snap["windows"]), 4)
        self.assertTrue(any(c["access_token"] == "fresh-tok" for c in renewed))
        self.assertTrue(any(c.get("project_id") == "proj-1" for c in renewed))

    def test_oauth_client_discovery_from_env_and_local_file(self):
        fake_id = "1234567890-abcdef123456.apps.googleusercontent.com"
        fake_sec = "GOCSPX-" + ("a" * 28)
        cid, csec = ag.oauth_client(environ={"ANTIGRAVITY_OAUTH_CLIENT_ID": fake_id,
                                             "ANTIGRAVITY_OAUTH_CLIENT_SECRET": fake_sec})
        self.assertEqual((cid, csec), (fake_id, fake_sec))
        with tempfile.TemporaryDirectory() as tmp:
            bundle = os.path.join(tmp, "main.js")
            with open(bundle, "w", encoding="utf-8") as fh:
                fh.write(f'const id="{fake_id}";const s="{fake_sec}";')
            cid2, csec2 = ag.oauth_client(environ={}, candidate_files=[bundle])
            self.assertEqual((cid2, csec2), (fake_id, fake_sec))
        with self.assertRaises(ag.AntigravityError) as ctx:
            ag.oauth_client(environ={}, candidate_files=[])
        self.assertEqual(ctx.exception.kind, "login")

    def test_oauth_falls_back_to_available_models_and_verifies_all_100(self):
        def opener(req, timeout=0):
            if req.full_url.endswith(":loadCodeAssist"):
                return Resp(json.dumps({"cloudaicompanionProject": "p1"}).encode())
            if req.full_url.endswith(":retrieveUserQuotaSummary"):
                raise http_error(req.full_url, 403, {"error": {"message": "not enabled"}})
            if req.full_url.endswith(":fetchAvailableModels"):
                return Resp(json.dumps({"models": {"gemini-3-pro": {"displayName": "Gemini 3 Pro",
                                                                    "quotaInfo": {"remainingFraction": 1.0}}}}).encode())
            if req.full_url.endswith(":retrieveUserQuota"):
                return Resp(json.dumps({"buckets": [{"modelId": "gemini-3-pro", "remainingFraction": 0.42}]}).encode())
            raise AssertionError(req.full_url)

        cred = {"access_token": "ok", "expires_at": 9999999999.0}
        snap = ag.fetch_oauth_quota(cred, opener=opener, now=100.0)
        self.assertEqual(snap["windows"][0]["label"], "Gemini Pro")
        self.assertAlmostEqual(snap["windows"][0]["used"], 58.0)

    def test_oauth_403_account_verification_does_not_leak_url(self):
        secret_url = "https://accounts.google.com/verify?token=SECRET_ACCOUNT_TOKEN"

        def opener(req, timeout=0):
            raise http_error(req.full_url, 403, {"error": {"message": f"Please verify your account at {secret_url}"}})

        cred = {"access_token": "ok", "expires_at": 9999999999.0}
        with self.assertRaises(ag.AntigravityError) as ctx:
            ag.fetch_oauth_quota(cred, opener=opener, now=100.0)
        self.assertEqual(ctx.exception.kind, "verify")
        self.assertNotIn("SECRET_ACCOUNT_TOKEN", ctx.exception.text)


class ProviderIntegrationTests(unittest.TestCase):
    def secrets(self):
        return SecretStore(primary=False, fallback=MemoryStore())

    def test_auto_mode_prefers_rpc_and_falls_back_to_oauth(self):
        sec = self.secrets()
        sec.set_json(SECRET_NAME, {"access_token": "tok"})
        rpc_up = {"on": True}

        def fake_rpc():
            if not rpc_up["on"]:
                raise ag.AntigravityError("offline", "not running")
            return {"windows": ag.parse_quota_summary(SAMPLE_SUMMARY), "source": "rpc", "source_label": "本机 Antigravity CLI"}

        def fake_oauth(cred, on_renew=None):
            return {"windows": [{"key": "gemini_session", "label": "Gemini 5 小时", "used": 85.0, "unit": "%"}],
                    "source": "oauth", "source_label": "Google 账号直连", "email": "a@b.com"}

        p = AntigravityProvider(sec, mode="auto", rpc_probe=fake_rpc, oauth_fetch=fake_oauth)
        alerts = []
        p.alert.connect(alerts.append)
        p.poll_once(now=1000.0)
        st = p.state(now=1000.0)
        self.assertTrue(st["ok"])
        self.assertEqual(p.last_source, "本机 Antigravity CLI")
        self.assertEqual(alerts, [])  # 首次读数静默建立基准

        # 关掉 CLI 后自动切 OAuth，且剩余跌到 15%（<=20%）触发通用低额度提醒
        rpc_up["on"] = False
        p.poll_once(now=1100.0)
        st = p.state(now=1100.0)
        self.assertTrue(st["ok"])
        self.assertEqual(p.last_source, "Google 账号直连")
        self.assertEqual(len(alerts), 1)
        self.assertIn("15%", alerts[0])

    def test_rpc_only_offline_reports_offline_reason(self):
        p = AntigravityProvider(self.secrets(), mode="rpc",
                                rpc_probe=lambda: (_ for _ in ()).throw(ag.AntigravityError("offline", "未运行")))
        p.poll_once(now=1000.0)
        st = p.state(now=1000.0)
        self.assertFalse(st["ok"])
        self.assertEqual(st["error"], "未运行")


if __name__ == "__main__":
    unittest.main()
