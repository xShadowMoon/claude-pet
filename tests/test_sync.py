"""验证多设备同步：密钥、只收局域网、按 message.id 跨设备去重、上报器只发数字。"""

import json
import os
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

from petapp import agent, common, sync_hub
from petapp.usage import cost_for_tokens


def rec(mid, t=(100, 20, 0, 0), provider="claude", model="claude-sonnet-4-5", proj="demo"):
    return {"h": sync_hub.id_hash(provider, mid), "p": provider, "ts": time.time(), "m": model,
            "proj": proj, "sid": "s1", "t": list(t)}


class TempData(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = common.DATA_DIR
        common.DATA_DIR = os.path.join(self.tmp.name, "data")
        cost = lambda m, tok, w1h, speed: cost_for_tokens(m, tok, w1h, speed, {})
        self.store = sync_hub.SyncStore(os.path.join(self.tmp.name, "store.json"), cost_fn=cost)

    def tearDown(self):
        common.DATA_DIR = self._old
        self.tmp.cleanup()


class StoreTests(TempData):
    def test_same_message_from_two_devices_counted_once(self):
        a = self.store.ingest({"device_id": "A", "name": "台式机", "records": [rec("m1"), rec("m2")]})
        b = self.store.ingest({"device_id": "B", "name": "笔记本", "records": [rec("m1")]})
        self.assertEqual((a["accepted"], b["accepted"], b["duplicates"]), (2, 0, 1))
        rows = {r["name"]: r for r in self.store.device_rows()}
        self.assertEqual(rows["台式机"]["r1"]["tokens"], 240)
        self.assertEqual(rows["笔记本"]["r1"]["tokens"], 0)

    def test_local_messages_win(self):
        local = {sync_hub.id_hash("claude", "m1")}
        r = self.store.ingest({"device_id": "A", "records": [rec("m1"), rec("m2")]}, local)
        self.assertEqual((r["accepted"], r["duplicates"]), (1, 1))

    def test_resend_is_idempotent_and_growth_adds_delta(self):
        self.store.ingest({"device_id": "A", "records": [rec("m1", (100, 20, 0, 0))]})
        again = self.store.ingest({"device_id": "A", "records": [rec("m1", (100, 20, 0, 0))]})
        self.assertEqual(again["duplicates"], 1)
        grew = self.store.ingest({"device_id": "A", "records": [rec("m1", (100, 50, 0, 0))]})
        self.assertEqual(grew["updated"], 1)
        day = self.store.devices["A"]["days"][time.strftime("%Y-%m-%d")]
        self.assertEqual((day["out"], day["msgs"]), (50, 1))
        self.assertGreater(day["cost"], 0)
        self.assertEqual(day["projects"]["demo"][1], 150)

    def test_unpriced_models_are_flagged_not_free(self):
        self.store.ingest({"device_id": "A", "records": [rec("m1", model="some-new-model")]})
        day = self.store.devices["A"]["days"][time.strftime("%Y-%m-%d")]
        self.assertEqual(day["unpriced"], 120)

    def test_codex_kept_separate(self):
        self.store.ingest({"device_id": "A", "records": [rec("r1", (100, 10, 50, 2), "codex")]})
        rows = self.store.device_rows()
        self.assertEqual(rows[0]["r1"]["codex_tokens"], 110)
        self.assertEqual(rows[0]["r1"]["tokens"], 0)

    def test_bad_records_ignored(self):
        r = self.store.ingest({"device_id": "A", "records": [{"h": "x"}, "junk", {"h": "a" * 20, "t": [1]}]})
        self.assertEqual(r["accepted"], 0)
        with self.assertRaises(ValueError):
            self.store.ingest({"records": []})

    def test_save_and_reload(self):
        self.store.ingest({"device_id": "A", "name": "台式机", "records": [rec("m1")],
                           "titles": {"s1": "修登录"}})
        self.store.save()
        again = sync_hub.SyncStore(self.store.path)
        self.assertEqual(again.device_rows()[0]["name"], "台式机")
        self.assertEqual(again.titles["s1"], "修登录")

    def test_online_flag(self):
        self.store.ingest({"device_id": "A", "records": []}, now=time.time() - 3600)
        self.assertFalse(self.store.device_rows()[0]["online"])


class NetworkRuleTests(unittest.TestCase):
    def test_allowed_clients(self):
        for ok in ("127.0.0.1", "192.168.1.5", "10.0.0.2", "172.16.3.4", "100.101.102.103", "::1",
                   "fd7a:115c:a1e0::1", "::ffff:192.168.1.9"):
            self.assertTrue(sync_hub.allowed_client(ok), ok)
        for bad in ("8.8.8.8", "1.2.3.4", "2001:4860:4860::8888", "garbage", "0.0.0.0"):
            self.assertFalse(sync_hub.allowed_client(bad), bad)


class ServerTests(TempData):
    def setUp(self):
        super().setUp()
        self.hub = sync_hub.SyncHub(self.store, port=0, host="127.0.0.1")
        self.assertTrue(self.hub.start())
        self.url = f"http://127.0.0.1:{self.hub.port}"

    def tearDown(self):
        self.hub.stop()
        super().tearDown()

    def post(self, path, body, secret):
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json",
                                              "Authorization": "Bearer " + secret})
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read())

    def test_secret_required(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.post("/api/ingest", {"device_id": "A", "records": []}, "wrong")
        self.assertEqual(ctx.exception.code, 401)
        out = self.post("/api/ingest", {"device_id": "A", "records": [rec("m1")]}, self.hub.secret)
        self.assertEqual(out["accepted"], 1)

    def test_secret_persisted_in_data_dir(self):
        self.assertTrue(os.path.exists(os.path.join(common.DATA_DIR, "sync_secret.txt")))
        old = self.hub.secret
        self.assertNotEqual(self.hub.rotate_secret(), old)

    def test_no_permission_endpoint(self):
        for path in ("/permission", "/e/done", "/debug"):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self.post(path, {}, self.hub.secret)
            self.assertEqual(ctx.exception.code, 404)

    def test_public_client_rejected(self):
        with mock.patch.object(sync_hub, "allowed_client", return_value=False):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(self.url + "/api/health", timeout=5)
            self.assertEqual(ctx.exception.code, 403)


class AgentTests(TempData):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp.name, "home")
        proj = os.path.join(self.home, ".claude", "projects", "D--code-demo")
        os.makedirs(proj)
        lines = [
            {"type": "custom-title", "sessionId": "s1", "customTitle": "修登录"},
            {"type": "user", "sessionId": "s1", "message": {"content": "这里是我的代码 SECRET_CODE"}},
            {"type": "assistant", "sessionId": "s1", "cwd": "D:\\code\\demo", "timestamp": "2026-11-01T01:00:00Z",
             "message": {"id": "msg_1", "model": "claude-sonnet-4-5", "content": [{"type": "text", "text": "PRIVATE"}],
                         "usage": {"input_tokens": 10, "output_tokens": 5}}},
            {"type": "assistant", "sessionId": "s1", "cwd": "D:\\code\\demo", "timestamp": "2026-11-01T01:00:01Z",
             "message": {"id": "msg_1", "model": "claude-sonnet-4-5", "usage": {"input_tokens": 10, "output_tokens": 40}}},
        ]
        with open(os.path.join(proj, "s1.jsonl"), "w", encoding="utf-8") as fh:
            for o in lines:
                fh.write(json.dumps(o) + "\n")
        self.env = mock.patch.dict(os.environ, {"HOME": self.home, "USERPROFILE": self.home}, clear=False)
        self.env.start()
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        os.environ.pop("CODEX_HOME", None)
        self.state_patch = mock.patch.object(agent, "STATE_PATH", os.path.join(self.tmp.name, "state.json"))
        self.state_patch.start()

    def tearDown(self):
        self.state_patch.stop()
        self.env.stop()
        super().tearDown()

    def test_agent_sends_only_numbers_and_merges_lines(self):
        sent = []

        class Resp:
            def __init__(self, data):
                self.data = data

            def read(self):
                return self.data

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(req, timeout=0):
            sent.append(json.loads(req.data))
            return Resp(json.dumps({"ok": True, "accepted": 1}).encode())
        cfg = {"hub": "http://127.0.0.1:47900", "secret": "k", "device_id": "dev", "name": "笔记本"}
        state = {}
        scanner = agent.Scanner(state, send_titles=True)
        with mock.patch("os.path.expanduser", return_value=self.home):
            new, n = agent.run_once(cfg, scanner, state, opener)
        self.assertEqual(n, 1)
        body = json.dumps(sent[0], ensure_ascii=False)
        self.assertNotIn("SECRET_CODE", body)
        self.assertNotIn("PRIVATE", body)
        self.assertNotIn("D:\\\\code", body)          # 不发完整路径，只发文件夹名
        r = sent[0]["records"][0]
        self.assertEqual(r["t"][:2], [10, 40])
        self.assertEqual(r["proj"], "demo")
        self.assertEqual(r["h"], sync_hub.id_hash("claude", "msg_1"))
        self.assertEqual(sent[0]["titles"], {"s1": "修登录"})
        # 再跑一次：没有新东西就不再发
        with mock.patch("os.path.expanduser", return_value=self.home):
            agent.run_once(cfg, scanner, state, opener)
        self.assertEqual(len(sent), 1)

    def test_titles_can_be_turned_off(self):
        scanner = agent.Scanner({}, send_titles=False)
        with mock.patch("os.path.expanduser", return_value=self.home):
            scanner.scan()
        recs, titles = scanner.batch()
        self.assertEqual(titles, {})
        self.assertEqual(len(recs), 1)

    def test_failed_push_keeps_pending(self):
        state = {}
        scanner = agent.Scanner(state)

        def down(req, timeout=0):
            raise urllib.error.URLError("down")
        cfg = {"hub": "http://x", "secret": "k", "device_id": "dev"}
        with mock.patch("os.path.expanduser", return_value=self.home):
            with self.assertRaises(urllib.error.URLError):
                agent.run_once(cfg, scanner, state, down)
        self.assertEqual(len(scanner.pending), 1)

    def test_end_to_end_with_real_hub(self):
        hub = sync_hub.SyncHub(self.store, port=0, host="127.0.0.1")
        hub.start()
        try:
            cfg = {"hub": f"http://127.0.0.1:{hub.port}", "secret": hub.secret, "device_id": "dev", "name": "笔记本"}
            state = {}
            with mock.patch("os.path.expanduser", return_value=self.home):
                agent.run_once(cfg, agent.Scanner(state), state)
            day = self.store.devices["dev"]["days"]["2026-11-01"] if "2026-11-01" in self.store.devices["dev"]["days"] \
                else next(iter(self.store.devices["dev"]["days"].values()))
            self.assertEqual(day["in"] + day["out"], 50)
        finally:
            hub.stop()

    def test_normalize_hub(self):
        self.assertEqual(agent.normalize_hub("100.1.2.3"), "http://100.1.2.3:47900")
        self.assertEqual(agent.normalize_hub("http://pc:5000/"), "http://pc:5000")

    def test_pairing_code_test_connection_and_agent_worker(self):
        self.assertEqual(
            agent.parse_pairing_text("http://192.168.1.48:47900 | secret_abc"),
            ("http://192.168.1.48:47900", "secret_abc"),
        )
        self.assertEqual(
            agent.parse_pairing_text("192.168.1.48 secret_xyz"),
            ("http://192.168.1.48:47900", "secret_xyz"),
        )
        self.assertEqual(agent.parse_pairing_text("192.168.1.48:47900"), ("", ""))

        # local_addresses must never include 169.254.x.x link-local virtual IPs
        for addr, _kind in sync_hub.local_addresses():
            self.assertFalse(addr.startswith("169.254."))

        hub = sync_hub.SyncHub(self.store, port=0, host="127.0.0.1")
        hub.start()
        try:
            url = f"http://127.0.0.1:{hub.port}"
            ok, msg = agent.test_connection(url, hub.secret, name="副机")
            self.assertTrue(ok, msg)
            ok_bad, msg_bad = agent.test_connection(url, "wrong_secret", name="副机")
            self.assertFalse(ok_bad)
            self.assertIn("密钥", msg_bad)

            cfg_path = os.path.join(self.tmp.name, "agent_cfg.json")
            state_path = os.path.join(self.tmp.name, "agent_st.json")
            cfg = agent.save_config(url, hub.secret, name="副机", enabled=True, path=cfg_path)
            self.assertEqual(agent.load_config(cfg_path)["hub"], url)

            seen_ok = []
            worker = agent.AgentWorker(
                on_status=lambda s: seen_ok.append(s) if s.get("state") == "ok" else None,
                config_path=cfg_path,
                state_path=state_path,
            )
            with mock.patch("os.path.expanduser", return_value=self.home):
                self.assertTrue(worker.start(cfg))
                deadline = time.time() + 5.0
                while time.time() < deadline and not seen_ok:
                    time.sleep(0.05)
                worker.stop()
            self.assertTrue(seen_ok, "AgentWorker should reach ok state against real SyncHub")
        finally:
            hub.stop()


if __name__ == "__main__":
    unittest.main()
