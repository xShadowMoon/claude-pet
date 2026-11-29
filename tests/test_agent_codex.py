# -*- coding: utf-8 -*-
"""验证上报器读 Codex 记录：新格式 token_usage_record、旧格式 event_msg/token_count，以及两种混在一起时不重复算。"""

import json
import os
import tempfile
import unittest

from petapp import agent


def meta():
    return [{"type": "session_meta", "payload": {"id": "sess-1", "cwd": "D:\\work\\pet"}},
            {"type": "turn_context", "payload": {"model": "gpt-5.5"}}]


def new_rec(rid, inp, out, total=None, cached=0):
    p = {"response_id": rid, "usage": {"input_tokens": inp, "output_tokens": out, "cached_input_tokens": cached}}
    if total is not None:
        p["thread_token_usage"] = {"input_tokens": total[0], "output_tokens": total[1]}
    return {"type": "token_usage_record", "timestamp": "2026-11-27T10:00:00Z", "payload": p}


def old_count(ts, last, total=None):
    info = {"last_token_usage": {"input_tokens": last[0], "output_tokens": last[1],
                                 "cached_input_tokens": last[2] if len(last) > 2 else 0}}
    if total is not None:
        info["total_token_usage"] = {"input_tokens": total[0], "output_tokens": total[1]}
    return {"type": "event_msg", "timestamp": ts, "payload": {"type": "token_count", "info": info}}


class AgentCodexTest(unittest.TestCase):
    def scan(self, lines):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "rollout.jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            for o in lines:
                fh.write(json.dumps(o, separators=(",", ":")) + "\n")
        sc = agent.Scanner({})
        sc._file(path, sc._codex_line)
        return sc, path

    def totals(self, sc):
        recs = list(sc.pending.values())
        return len(recs), sum(r["t"][0] for r in recs), sum(r["t"][1] for r in recs)

    def test_new_format(self):
        sc, _ = self.scan(meta() + [new_rec("r1", 100, 10, (100, 10)), new_rec("r2", 50, 5, (150, 15))])
        self.assertEqual(self.totals(sc), (2, 150, 15))
        r = next(iter(sc.pending.values()))
        self.assertEqual((r["p"], r["m"], r["proj"], r["sid"]), ("codex", "gpt-5.5", "pet", "sess-1"))

    def test_old_format_uses_last_token_usage(self):
        sc, _ = self.scan(meta() + [
            old_count("2026-11-27T10:00:00Z", (100, 10, 40), (100, 10)),
            old_count("2026-11-27T10:00:01Z", (100, 10, 40), (100, 10)),   # 同一个快照又写了一遍
            old_count("2026-11-27T10:01:00Z", (50, 5), (150, 15)),
        ])
        self.assertEqual(self.totals(sc), (2, 150, 15))
        cached = sorted(r["t"][2] for r in sc.pending.values())
        self.assertEqual(cached, [0, 40])

    def test_old_format_without_total(self):
        sc, _ = self.scan(meta() + [old_count("2026-11-27T10:00:00Z", (70, 7))])
        self.assertEqual(self.totals(sc), (1, 70, 7))

    def test_both_formats_for_same_request_count_once(self):
        # 新格式在前，旧格式快照跟在后面
        sc, _ = self.scan(meta() + [
            new_rec("r1", 100, 10, (100, 10)),
            old_count("2026-11-27T10:00:00Z", (100, 10), (100, 10)),
            new_rec("r2", 50, 5, (150, 15)),
            old_count("2026-11-27T10:01:00Z", (50, 5), (150, 15)),
        ])
        self.assertEqual(self.totals(sc), (2, 150, 15))
        # 旧格式在前，新格式在后
        sc, _ = self.scan(meta() + [
            old_count("2026-11-27T10:00:00Z", (100, 10), (100, 10)),
            new_rec("r1", 100, 10, (100, 10)),
        ])
        self.assertEqual(self.totals(sc), (1, 100, 10))
        # 新格式没有累计数时，也不和后面的旧格式重复
        sc, _ = self.scan(meta() + [
            new_rec("r1", 100, 10),
            old_count("2026-11-27T10:00:00Z", (100, 10), (100, 10)),
        ])
        self.assertEqual(self.totals(sc), (1, 100, 10))

    def test_rescan_does_not_resend(self):
        sc, path = self.scan(meta() + [old_count("2026-11-27T10:00:00Z", (100, 10), (100, 10))])
        recs, _ = sc.batch()
        sc.acked(recs, {})
        sc.files.clear()            # 记录读到哪的位置丢了，从头再读一遍
        sc._file(path, sc._codex_line)
        self.assertEqual(sc.pending, {})


if __name__ == "__main__":
    unittest.main()
