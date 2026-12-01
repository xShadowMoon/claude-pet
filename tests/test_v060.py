# -*- coding: utf-8 -*-
"""v0.6.0 单元测试：动作状态切换、全局热键解析、脱敏备份恢复与自定义中转预设。"""

import json
import os
import tempfile
import unittest
import zipfile

from petapp import backup, hotkeys
from petapp.providers import custom
from petapp.sessions import Session, SessionTracker, describe_tool
from petapp.states import EVENT_MAP


class ActionTransitionTests(unittest.TestCase):
    def test_post_tool_use_transitions_back_to_thinking_or_agent(self):
        tr = SessionTracker()
        now = 1000.0
        tr.apply({"hook_event_name": "UserPromptSubmit", "session_id": "s1", "prompt": "hi"}, now)
        self.assertEqual(tr.display(), "thinking")

        tr.apply({"hook_event_name": "PreToolUse", "session_id": "s1",
                  "tool_name": "Bash", "tool_input": {"command": "pytest"}}, now + 1)
        self.assertEqual(tr.display(), "running")

        upd = tr.apply({"hook_event_name": "PostToolUse", "session_id": "s1", "tool_name": "Bash"}, now + 2)
        self.assertTrue(upd["quiet"])
        self.assertEqual(tr.display(), "thinking")

        # When a subagent is still active, PostToolUse keeps "agent" instead of dropping to thinking
        tr.apply({"hook_event_name": "SubagentStart", "session_id": "s1", "agent_type": "Explore"}, now + 3)
        self.assertEqual(tr.display(), "agent")
        tr.apply({"hook_event_name": "PreToolUse", "session_id": "s1", "tool_name": "Read",
                  "tool_input": {"file_path": "a.py"}}, now + 4)
        self.assertEqual(tr.display(), "reading")
        tr.apply({"hook_event_name": "PostToolUse", "session_id": "s1", "tool_name": "Read"}, now + 5)
        self.assertEqual(tr.display(), "agent")

        # Interrupt clears tool/waiting pose back to thinking
        tr.apply({"hook_event_name": "PermissionRequest", "session_id": "s1",
                  "tool_name": "Bash", "tool_input": {"command": "rm -rf x"}}, now + 6)
        self.assertEqual(tr.display(), "waiting")
        tr.apply({"hook_event_name": "SubagentStop", "session_id": "s1", "agent_type": "Explore"}, now + 6.5)
        tr.apply({"hook_event_name": "PostToolUseFailure", "session_id": "s1",
                  "tool_name": "Bash", "is_interrupt": True}, now + 7)
        self.assertEqual(tr.display(), "thinking")

    def test_session_end_resets_base_state_rule(self):
        self.assertEqual(EVENT_MAP["session_end"].get("reset_base"), "idle")

    def test_sync_derived_state_and_codex_interrupt(self):
        from petapp.window import Pet

        applied = []

        class StubPet:
            tracker = SessionTracker()
            focus_on = False
            focus_phase = "work"
            base_state = "working"
            state = "working"
            walk_target = "something"
            _dragging = False
            _overlay_until = 0.0
            codex_on = True
            _claude_at = 0.0
            _last_event_at = 0.0
            _derived_base = Pet._derived_base
            _sync_derived_state = Pet._sync_derived_state
            on_codex = Pet.on_codex

            def _apply_state(self, name, force=False):
                self.state = name
                applied.append(name)

            def _refresh_views(self):
                pass

            def _react(self, *args, **kwargs):
                pass

        p = StubPet()
        p.tracker = SessionTracker()
        # Active Codex session -> working
        s = Session("codex:t1")
        s.provider = "codex"
        s.state = "working"
        s.kind = "running"
        p.tracker.sessions["codex:t1"] = s
        p._sync_derived_state()
        self.assertEqual(p.base_state, "running")
        self.assertEqual(p.state, "running")

        # Codex interrupt immediately resets pet back to idle (does NOT linger 150s)
        p.on_codex({
            "id": "codex:t1", "cwd": "", "title": "T", "source": "Codex",
            "state": "idle", "kind": "idle", "activity": "已停止",
            "last_event_at": 2000.0, "event": "interrupt",
        })
        self.assertEqual(p.base_state, "idle")
        self.assertEqual(p.state, "idle")

        # Removing an active Codex session also resets immediately
        s.state = "working"
        s.kind = "working"
        p._sync_derived_state()
        self.assertEqual(p.state, "working")
        p.on_codex({"id": "codex:t1", "removed": True})
        self.assertEqual(p.base_state, "idle")
        self.assertEqual(p.state, "idle")

    def test_describe_tool_restores_real_kind_for_approval(self):
        kind, text, _ = describe_tool("Bash", {"command": "pytest -q"})
        self.assertEqual(kind, "running")
        self.assertIn("pytest", text)
        kind2, _, _ = describe_tool("Edit", {"file_path": "/tmp/foo.py"})
        self.assertEqual(kind2, "working")


class HotkeyTests(unittest.TestCase):
    def test_parse_shortcut_valid_and_invalid(self):
        mods, vk, label = hotkeys.parse_shortcut("alt+shift+p")
        self.assertEqual(mods, hotkeys.MOD_ALT | hotkeys.MOD_SHIFT)
        self.assertEqual(vk, ord("P"))
        self.assertEqual(label, "Alt+Shift+P")

        mods2, vk2, label2 = hotkeys.parse_shortcut("Ctrl+Alt+F9")
        self.assertEqual(mods2, hotkeys.MOD_CONTROL | hotkeys.MOD_ALT)
        self.assertEqual(vk2, 0x78)
        self.assertEqual(label2, "Ctrl+Alt+F9")

        self.assertIsNone(hotkeys.parse_shortcut(""))
        self.assertIsNone(hotkeys.parse_shortcut("P"))
        self.assertIsNone(hotkeys.parse_shortcut("Ctrl+UnknownKey"))
        self.assertIsNone(hotkeys.parse_shortcut("Foo+P"))

    def test_manager_handles_disable_and_non_windows_safely(self):
        mgr = hotkeys.GlobalHotkeyManager(app=None)
        ok, _ = mgr.register("boss", "", lambda: None)
        self.assertTrue(ok)
        self.assertEqual(mgr.status("boss")["spec"], "")
        ok_bad, _ = mgr.register("boss", "InvalidKey", lambda: None)
        self.assertFalse(ok_bad)
        mgr.stop()


class BackupTests(unittest.TestCase):
    def test_export_import_roundtrip_and_secret_redaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            src_data = os.path.join(tmp, "src_data")
            src_assets = os.path.join(tmp, "src_assets")
            os.makedirs(os.path.join(src_data, "updates"), exist_ok=True)
            os.makedirs(os.path.join(src_assets, "skins", "mycat"), exist_ok=True)

            with open(os.path.join(src_data, "stats.json"), "w", encoding="utf-8") as fh:
                json.dump({"turns": 12}, fh)
            with open(os.path.join(src_data, "sync_secret.txt"), "w", encoding="utf-8") as fh:
                fh.write("TOP_SECRET_KEY")
            with open(os.path.join(src_data, "agent_config.json"), "w", encoding="utf-8") as fh:
                json.dump({"hub": "http://192.168.1.48:47900", "secret": "SECRET99", "enabled": True}, fh)
            with open(os.path.join(src_data, "updates", "old.log"), "w", encoding="utf-8") as fh:
                fh.write("ignore me")
            with open(os.path.join(src_assets, "skins", "mycat", "06_idle.gif"), "wb") as fh:
                fh.write(b"GIF89a_FAKE")

            zip_redacted = os.path.join(tmp, "backup_redacted.zip")
            manifest = backup.export_backup(
                zip_redacted,
                data_dir=src_data,
                asset_dir=src_assets,
                settings_dict={"theme": "dark", "proxy_url": "http://user:pass@127.0.0.1:7890"},
                include_secrets=False,
            )
            self.assertEqual(manifest["skin_count"], 1)
            self.assertFalse(manifest["include_secrets"])

            with zipfile.ZipFile(zip_redacted, "r") as zf:
                names = set(zf.namelist())
                self.assertNotIn("data/sync_secret.txt", names)
                self.assertNotIn("data/updates/old.log", names)
                self.assertIn("data/stats.json", names)
                self.assertIn("assets/skins/mycat/06_idle.gif", names)
                ag = json.loads(zf.read("data/agent_config.json").decode("utf-8"))
                self.assertEqual(ag["secret"], "")
                self.assertFalse(ag["enabled"])
                st_out = json.loads(zf.read("settings.json").decode("utf-8"))
                self.assertEqual(st_out["proxy_url"], "http://***@127.0.0.1:7890")

            dst_data = os.path.join(tmp, "dst_data")
            dst_assets = os.path.join(tmp, "dst_assets")
            res = backup.import_backup(zip_redacted, data_dir=dst_data, asset_dir=dst_assets)
            self.assertEqual(res["settings"]["theme"], "dark")
            self.assertEqual(res["skin_files"], 1)
            self.assertTrue(os.path.isfile(os.path.join(dst_data, "stats.json")))
            self.assertTrue(os.path.isfile(os.path.join(dst_assets, "skins", "mycat", "06_idle.gif")))

            # With include_secrets=True, secret file is preserved
            zip_full = os.path.join(tmp, "backup_full.zip")
            backup.export_backup(zip_full, data_dir=src_data, asset_dir=src_assets, include_secrets=True)
            with zipfile.ZipFile(zip_full, "r") as zf:
                self.assertIn("data/sync_secret.txt", zf.namelist())

    def test_import_rejects_zip_slip_and_invalid_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            evil_zip = os.path.join(tmp, "evil.zip")
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("manifest.json", "{}")
                zf.writestr("data/../../escape.txt", "bad")
            with self.assertRaises(ValueError):
                backup.import_backup(evil_zip, data_dir=os.path.join(tmp, "d"), asset_dir=os.path.join(tmp, "a"))

            bad_zip = os.path.join(tmp, "not_backup.zip")
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("random.txt", "hello")
            with self.assertRaises(ValueError):
                backup.import_backup(bad_zip, data_dir=os.path.join(tmp, "d"), asset_dir=os.path.join(tmp, "a"))


class CustomPresetTests(unittest.TestCase):
    def test_relay_grants_preset_available(self):
        keys = {k for k, _label, _cfg in custom.PRESETS}
        self.assertIn("relay_grants", keys)
        self.assertIn("openrouter", keys)
        self.assertIn("siliconflow", keys)
        self.assertIn("kimi", keys)


if __name__ == "__main__":
    unittest.main()
