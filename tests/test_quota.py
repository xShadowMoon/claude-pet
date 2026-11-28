"""验证额度获取：多个凭据来源、过期、401 后重读、429 退避、命令行兜底解析、旧数据过期。

全部用替身，不联网、不启动真的 claude。
"""

import datetime
import io
import json
import os
import tempfile
import time
import unittest
import urllib.error
from unittest import mock

from petapp import claude_auth, common, usage, usage_cli
from petapp.claude_auth import Credential
from petapp.usage import QuotaError, QuotaFetcher


def blob(token, expires_ms, refresh="r"):
    return json.dumps({"claudeAiOauth": {"accessToken": token, "refreshToken": refresh,
                                         "expiresAt": expires_ms, "subscriptionType": "pro"}})


def snap(source="api"):
    return {"fetched_at": time.time(), "source": source, "plan": "", "money": [], "extra": {},
            "breakdown": [], "windows": [{"key": "five_hour", "label": "5 小时", "used": 10.0,
                                          "resets_at": time.time() + 3600}]}


class TempData(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = common.DATA_DIR
        common.DATA_DIR = os.path.join(self.tmp.name, "data")

    def tearDown(self):
        common.DATA_DIR = self._old
        self.tmp.cleanup()


class CredentialTests(TempData):
    def test_missing_everywhere(self):
        path = os.path.join(self.tmp.name, "nope.json")
        self.assertIsNone(claude_auth.find(environ={}, path=path, wincred_reader=lambda t: None))

    def test_order_env_file_wincred(self):
        path = os.path.join(self.tmp.name, "cred.json")
        future = (time.time() + 3600) * 1000
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(blob("file-token", future))
        wc = lambda t: blob("win-token", future) if t == "Claude Code-credentials" else None
        got = claude_auth.find(environ={"CLAUDE_CODE_OAUTH_TOKEN": "env-token"}, path=path, wincred_reader=wc)
        self.assertEqual(got.source, "env")
        got = claude_auth.find(environ={}, path=path, wincred_reader=wc)
        self.assertEqual((got.source, got.token, got.plan), ("file", "file-token", "pro"))
        got = claude_auth.find(environ={}, path=os.path.join(self.tmp.name, "x"), wincred_reader=wc)
        self.assertEqual(got.source, "wincred")

    def test_expired_file_falls_through_to_valid_wincred(self):
        path = os.path.join(self.tmp.name, "cred.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(blob("old", (time.time() - 60) * 1000))
        wc = lambda t: blob("fresh", (time.time() + 3600) * 1000)
        got = claude_auth.find(environ={}, path=path, wincred_reader=wc)
        self.assertEqual(got.token, "fresh")

    def test_all_expired_returns_first_so_caller_knows(self):
        path = os.path.join(self.tmp.name, "cred.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(blob("old", (time.time() - 60) * 1000))
        got = claude_auth.find(environ={}, path=path, wincred_reader=lambda t: None)
        self.assertTrue(got.expired())

    def test_wincred_utf16_and_seconds_expiry(self):
        text = json.dumps({"claudeAiOauth": {"accessToken": "t", "expiresAt": time.time() + 3600}})
        cred = claude_auth.from_wincred(reader=lambda t: text, targets=["x"])
        self.assertFalse(cred.expired())

    def test_repr_never_contains_token(self):
        cred = Credential("sk-ant-oat-secret", time.time() + 100, "pro", "file")
        self.assertNotIn("secret", repr(cred))


class FakeApi:
    def __init__(self, results):
        self.results = list(results)
        self.tokens = []

    def __call__(self, cred):
        self.tokens.append(cred.token)
        r = self.results.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class FetcherTests(TempData):
    def make(self, creds, api_results, cli=None):
        creds = list(creds)
        finder = lambda: creds.pop(0) if len(creds) > 1 else creds[0]
        api = FakeApi(api_results)
        cli_calls = []

        def fake_cli():
            cli_calls.append(1)
            if isinstance(cli, Exception):
                raise cli
            return cli or snap("cli")
        f = QuotaFetcher(finder=finder, api=api, cli=fake_cli)
        return f, api, cli_calls

    def test_valid_token_uses_api(self):
        f, api, cli = self.make([Credential("a", time.time() + 3600)], [snap()])
        self.assertEqual(f.fetch()["source"], "api")
        self.assertEqual(cli, [])

    def test_no_login_uses_cli(self):
        f, api, cli = self.make([None], [])
        self.assertEqual(f.fetch()["source"], "cli")
        self.assertEqual(api.tokens, [])

    def test_no_login_and_no_cli_reports_login(self):
        f, api, cli = self.make([None], [])
        f.cli_allowed = False
        with self.assertRaises(QuotaError) as ctx:
            f.fetch()
        self.assertEqual(ctx.exception.kind, "login")

    def test_expired_without_cli_reports_expired(self):
        f, api, cli = self.make([Credential("a", time.time() - 10)], [])
        f.cli_allowed = False
        with self.assertRaises(QuotaError) as ctx:
            f.fetch()
        self.assertEqual(ctx.exception.kind, "expired")

    def test_401_rereads_and_retries_with_new_token(self):
        old = Credential("old", time.time() + 3600)
        new = Credential("new", time.time() + 3600)
        f, api, cli = self.make([old, new], [QuotaError("unauthorized", "x"), snap()])
        self.assertEqual(f.fetch()["source"], "api")
        self.assertEqual(api.tokens, ["old", "new"])
        self.assertEqual(cli, [])

    def test_401_same_token_falls_back_to_cli(self):
        old = Credential("old", time.time() + 3600)
        f, api, cli = self.make([old, old], [QuotaError("unauthorized", "x")])
        self.assertEqual(f.fetch()["source"], "cli")
        self.assertEqual(api.tokens, ["old"])

    def test_401_and_cli_fails_reports_expired(self):
        old = Credential("old", time.time() + 3600)
        f, api, cli = self.make([old, old], [QuotaError("unauthorized", "x")],
                                cli=usage_cli.CliError("没找到命令行版 claude"))
        with self.assertRaises(QuotaError) as ctx:
            f.fetch()
        self.assertEqual(ctx.exception.kind, "expired")
        self.assertIn("命令行兜底", ctx.exception.text)

    def test_rate_limit_does_not_run_cli(self):
        f, api, cli = self.make([Credential("a", time.time() + 3600)], [QuotaError("rate", "x", 120)])
        with self.assertRaises(QuotaError) as ctx:
            f.fetch()
        self.assertEqual(ctx.exception.kind, "rate")
        self.assertEqual(cli, [])

    def test_cli_not_run_twice_within_gap(self):
        f, api, cli = self.make([None], [])
        f.fetch()
        with self.assertRaises(QuotaError):
            f.fetch()
        self.assertEqual(len(cli), 1)

    def test_expiring_soon_uses_cli_to_let_claude_refresh(self):
        f, api, cli = self.make([Credential("a", time.time() + 120)], [snap()])
        self.assertEqual(f.fetch()["source"], "cli")
        self.assertEqual(api.tokens, [])

    def test_expiring_soon_cli_failure_still_uses_api(self):
        f, api, cli = self.make([Credential("a", time.time() + 120)], [snap()],
                                cli=usage_cli.CliError("x"))
        self.assertEqual(f.fetch()["source"], "api")


class ApiTests(unittest.TestCase):
    def http_error(self, code, headers=None):
        return urllib.error.HTTPError("u", code, "x", headers or {}, io.BytesIO(b""))

    def test_status_mapping(self):
        cred = Credential("t", time.time() + 3600)
        for code, kind in ((401, "unauthorized"), (403, "unauthorized"), (500, "server")):
            def opener(req, timeout=0, code=code):
                raise self.http_error(code)
            with self.assertRaises(QuotaError) as ctx:
                usage.fetch_quota_api(cred, opener)
            self.assertEqual(ctx.exception.kind, kind)

    def test_429_reads_retry_after(self):
        cred = Credential("t", time.time() + 3600)

        def opener(req, timeout=0):
            raise self.http_error(429, {"Retry-After": "900"})
        with self.assertRaises(QuotaError) as ctx:
            usage.fetch_quota_api(cred, opener)
        self.assertEqual((ctx.exception.kind, ctx.exception.retry_after), ("rate", 900.0))

    def test_network_error(self):
        def opener(req, timeout=0):
            raise urllib.error.URLError("down")
        with self.assertRaises(QuotaError) as ctx:
            usage.fetch_quota_api(Credential("t"), opener)
        self.assertEqual(ctx.exception.kind, "net")

    def test_token_only_in_auth_header(self):
        seen = {}

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(req, timeout=0):
            seen["auth"] = req.get_header("Authorization")
            seen["ua"] = req.get_header("User-agent")
            return Resp(json.dumps({"five_hour": {"utilization": 12, "resets_at": None}}).encode())
        out = usage.fetch_quota_api(Credential("tok", source="wincred"), opener)
        self.assertEqual(seen["auth"], "Bearer tok")
        self.assertTrue(seen["ua"].startswith("claude-pet/"))     # 不伪装成 Claude Code
        self.assertEqual(out["cred_source"], "wincred")

    def test_backoff(self):
        self.assertEqual(usage.next_backoff(300), 600)
        self.assertEqual(usage.next_backoff(1500), usage.RATE_BACKOFF_MAX_S)
        self.assertEqual(usage.next_backoff(300, retry_after=1200), 1200)
        self.assertEqual(usage.next_backoff(300, retry_after=99999), usage.RATE_BACKOFF_MAX_S)


class CliParseTests(TempData):
    NOW = datetime.datetime(2026, 10, 20, 14, 0).timestamp()

    def test_one_line_format(self):
        text = "Current session: 12% used · resets 6pm\nCurrent week (all models): 34% used · resets Oct 29, 6pm"
        wins = {w["key"]: w for w in usage_cli.parse_usage_text(text, self.NOW)}
        self.assertEqual(wins["five_hour"]["used"], 12)
        self.assertEqual(wins["seven_day"]["used"], 34)
        self.assertEqual(datetime.datetime.fromtimestamp(wins["five_hour"]["resets_at"]).hour, 18)
        r = datetime.datetime.fromtimestamp(wins["seven_day"]["resets_at"])
        self.assertEqual((r.month, r.day, r.hour), (10, 29, 18))

    def test_multi_line_format_with_ansi_and_left(self):
        text = ("\x1b[1mCurrent session\x1b[0m\n  ███  44% used\n  Resets 6pm (America/Los_Angeles)\n"
                "Current week (all models)\n 45% left\n Resets Oct 29, 6pm\n"
                "Current week (Opus)\n 3% used\n")
        wins = {w["key"]: w for w in usage_cli.parse_usage_text(text, self.NOW)}
        self.assertEqual(wins["five_hour"]["used"], 44)
        self.assertEqual(wins["seven_day"]["used"], 55)
        self.assertEqual(wins["seven_day_opus"]["used"], 3)

    REAL = ("Warning: this sign-in ends between Dec 2, 9am and Dec 3, 9am (America/Los_Angeles)."
            " Run /login to stay signed in.\n\n"
            "Current session: 40% used · resets Nov 27, 11:30pm (America/Los_Angeles)\n"
            "Current week (all models): 62% used · resets Dec 1, 8pm (America/Los_Angeles)\n\n"
            "Last 24h · 27 requests\n"
            "96%  Start fresh…\n")

    def test_real_usage_output(self):
        now = datetime.datetime(2026, 11, 27, 12, 0, tzinfo=datetime.timezone.utc).timestamp()
        wins = {w["key"]: w for w in usage_cli.parse_usage_text(self.REAL, now)}
        self.assertEqual(set(wins), {"five_hour", "seven_day"})
        self.assertEqual(wins["five_hour"]["used"], 40)
        self.assertEqual(wins["seven_day"]["used"], 62)
        utc = datetime.timezone.utc
        # 按 America/Los_Angeles 算：11 月 27 日 23:30 太平洋时间 = 11 月 28 日 07:30 UTC
        self.assertEqual(datetime.datetime.fromtimestamp(wins["five_hour"]["resets_at"], utc),
                         datetime.datetime(2026, 11, 28, 7, 30, tzinfo=utc))
        self.assertEqual(datetime.datetime.fromtimestamp(wins["seven_day"]["resets_at"], utc),
                         datetime.datetime(2026, 12, 2, 4, 0, tzinfo=utc))

    def test_real_usage_signin_warning(self):
        now = datetime.datetime(2026, 11, 27, 12, 0, tzinfo=datetime.timezone.utc).timestamp()
        warn = usage_cli.parse_signin_warning(self.REAL, now)
        self.assertIn("sign-in ends between", warn["text"])
        utc = datetime.timezone.utc
        self.assertEqual(datetime.datetime.fromtimestamp(warn["from"], utc).day, 2)
        self.assertEqual(datetime.datetime.fromtimestamp(warn["to"], utc), datetime.datetime(2026, 12, 3, 17, 0, tzinfo=utc))
        note = usage_cli.signin_note(warn, now)
        self.assertIn("claude auth login", note)
        self.assertIn("到期", note)
        self.assertEqual(usage_cli.signin_note(warn, warn["to"] + 3 * 86400), "")   # 过期很久就不提了
        self.assertIsNone(usage_cli.parse_signin_warning("Current session: 4% used", now))
        # 截断的写法（只有 between 没有 and）也认得出是登录提醒
        warn = usage_cli.parse_signin_warning("Warning: this sign-in ends between …\nCurrent session: 4% used", now)
        self.assertIsNotNone(warn)
        self.assertIn("快到期", usage_cli.signin_note(warn, now))
        # 整条走 fetch：快照里带上提醒，面板/提示里能看到
        snap = usage_cli.fetch(exe="claude", runner=lambda cmd, **kw: mock.Mock(stdout=self.REAL.encode("utf-8"), stderr=b""),
                              now=now)
        self.assertEqual(len(snap["windows"]), 2)
        self.assertIsNotNone(snap["signin_warning"])

    def test_reset_rolls_over(self):
        t = usage_cli.parse_reset("1pm", self.NOW)          # 已经过了 13 点 -> 明天
        self.assertGreater(t, self.NOW)
        self.assertLess(t - self.NOW, 86400)
        t = usage_cli.parse_reset("Jan 3", self.NOW)        # 一月 -> 明年
        self.assertEqual(datetime.datetime.fromtimestamp(t).year, 2027)
        self.assertIsNone(usage_cli.parse_reset("someday", self.NOW))

    def test_fetch_builds_snapshot_and_detects_logged_out(self):
        class Proc:
            def __init__(self, out):
                self.stdout, self.stderr = out.encode(), b""
        good = lambda cmd, **kw: Proc("Current session: 20% used · resets 6pm")
        out = usage_cli.fetch(exe="claude", runner=good, now=self.NOW)
        self.assertEqual(out["source"], "cli")
        self.assertEqual(out["windows"][0]["label"], "5 小时")
        bad = lambda cmd, **kw: Proc("Invalid API key · Please run /login")
        with self.assertRaises(usage_cli.CliError) as ctx:
            usage_cli.fetch(exe="claude", runner=bad, now=self.NOW)
        self.assertIn("没登录", str(ctx.exception))

    def test_probe_is_quiet(self):
        seen = {}

        class Proc:
            stdout, stderr = b"Current session: 1% used", b""

        def runner(cmd, **kw):
            seen["cmd"], seen["kw"] = cmd, kw
            return Proc()
        usage_cli.fetch(exe="claude", runner=runner)
        cmd, kw = seen["cmd"], seen["kw"]
        self.assertIn("--no-session-persistence", cmd)
        self.assertIn("--strict-mcp-config", cmd)
        self.assertEqual(cmd[cmd.index("--setting-sources") + 1], "user")
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
        self.assertTrue(json.loads(cmd[cmd.index("--settings") + 1])["disableAllHooks"])
        self.assertEqual(kw["env"]["CLAUDE_CODE_SKIP_PROMPT_HISTORY"], "1")
        self.assertNotIn("CLAUDE_CODE_SESSION_ID", usage_cli.build_env({"CLAUDE_CODE_SESSION_ID": "x"}))
        self.assertEqual(usage_cli.build_env({"CLAUDE_CODE_OAUTH_TOKEN": "t"})["CLAUDE_CODE_OAUTH_TOKEN"], "t")
        self.assertTrue(usage_cli.is_probe_cwd(kw["cwd"]))
        self.assertEqual(os.listdir(kw["cwd"]), [])            # 专用空目录

    def test_missing_cli(self):
        with mock.patch.object(usage_cli, "find_claude", return_value=None):
            with self.assertRaises(usage_cli.CliError):
                usage_cli.run_usage()


class HubTests(TempData):
    def hub(self, fetcher):
        h = usage.UsageHub(fetch_quota=True, fetcher=fetcher)
        return h

    def test_stale_data_not_shown(self):
        h = self.hub(QuotaFetcher(finder=lambda: None, cli=lambda: snap("cli")))
        h.quota = snap()
        h.quota["fetched_at"] = time.time() - 31 * 60
        self.assertIsNone(h.window("five_hour"))
        self.assertIn("前的数据", h.age_text())
        self.assertIn("旧数字不显示", h.stale_note())
        h.quota["fetched_at"] = time.time() - 5 * 60
        self.assertEqual(h.window("five_hour")["used"], snap()["windows"][0]["used"])

    def test_after_reset_and_refetch_20s_later(self):
        h = self.hub(QuotaFetcher(finder=lambda: None, cli=lambda: snap("cli")))
        now = time.time()
        h.quota = snap()
        h.quota["windows"][0]["resets_at"] = now - 1
        w = h.window("five_hour")
        self.assertTrue(w["after_reset"])
        self.assertEqual(w["used"], 0.0)
        s = {"windows": [{"key": "five_hour", "resets_at": now + 100}]}
        self.assertAlmostEqual(h._next_due(s, now=now), now + 120, delta=1)

    def test_error_kinds_and_last_good_kept(self):
        def boom():
            raise QuotaError("net", "连不上")
        f = QuotaFetcher(finder=lambda: Credential("t", time.time() + 3600))
        f.api = lambda c: boom()
        h = self.hub(f)
        h.quota = snap()
        h._quota_once(300)
        self.assertEqual(h.error_kind, "net")
        self.assertEqual(h.error_short(), "网络问题")
        self.assertIsNotNone(h.window("five_hour"))       # 上次的好数据还在

    def test_rate_limit_backoff_in_loop(self):
        f = QuotaFetcher(finder=lambda: Credential("t", time.time() + 3600))

        def limited(c):
            raise QuotaError("rate", "x", None)
        f.api = limited
        h = self.hub(f)
        due, backoff = h._quota_once(300)
        self.assertEqual(backoff, 600)
        self.assertEqual(h.error_short(), "被限流")
        self.assertAlmostEqual(due - time.time(), 600, delta=2)

    def test_signin_warning_kept_until_cli_says_otherwise(self):
        warn = {"text": "Warning: this sign-in ends between …", "from": None, "to": time.time() + 86400}
        h = self.hub(QuotaFetcher(finder=lambda: Credential("t", time.time() + 3600), api=lambda c: snap()))
        h.quota = dict(snap("cli"), signin_warning=warn)
        h._quota_once(300)                                  # 接口拿到的新数据不带提醒，沿用
        self.assertIn("claude auth login", h.signin_note())
        self.assertIn("快要重新登录", h.tooltip())
        h.fetcher = QuotaFetcher(finder=lambda: None, cli=lambda: dict(snap("cli"), signin_warning=None))
        h._quota_once(300)                                  # 命令行这次没说，就不提了
        self.assertEqual(h.signin_note(), "")

    def test_success_clears_error_and_records_source(self):
        h = self.hub(QuotaFetcher(finder=lambda: None, cli=lambda: snap("cli")))
        h.quota_error, h.error_kind = "x", "login"
        h._quota_once(300)
        self.assertEqual(h.quota_error, "")
        self.assertEqual(h.source_text(), "命令行 /usage 兜底")


if __name__ == "__main__":
    unittest.main()
