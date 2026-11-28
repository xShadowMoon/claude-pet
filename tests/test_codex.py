"""验证 Codex 事件解析、状态转换与增量读取。"""

import datetime
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from petapp.codex import CodexMonitor, CodexReader, normalize_limits, tool_description
from petapp.sessions import SessionTracker


class CodexReaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = time.time()
        d = datetime.date.today()
        folder = self.root / 'sessions' / f'{d.year:04}' / f'{d.month:02}' / f'{d.day:02}'
        folder.mkdir(parents=True)
        self.path = folder / 'rollout-test.jsonl'
        self.reader = CodexReader(self.root)
        self.write('session_meta', {'id':'abc', 'source':'vscode', 'cwd':'D:/test', 'originator':'Codex Desktop'})

    def tearDown(self):
        self.temp.cleanup()

    def write(self, typ, payload):
        ts = datetime.datetime.fromtimestamp(self.now, datetime.timezone.utc).isoformat()
        with self.path.open('a', encoding='utf-8') as f:
            f.write(json.dumps({'timestamp':ts, 'type':typ, 'payload':payload}) + '\n')

    def poll(self):
        return self.reader.poll(self.now, force=True)

    def test_bootstrap_does_not_replay_completion(self):
        self.write('event_msg', {'type':'task_started', 'turn_id':'1'})
        self.write('event_msg', {'type':'task_complete', 'turn_id':'1', 'last_agent_message':'完成'})
        s = self.poll()[0]
        self.assertEqual(s['id'], 'codex:abc')
        self.assertEqual(s['state'], 'idle')
        self.assertIsNone(s['event'])
        self.assertEqual(self.poll(), [])

    def test_incremental_turn_and_tokens(self):
        self.poll()
        self.write('event_msg', {'type':'task_started', 'turn_id':'1'})
        self.assertEqual(self.poll()[0]['event'], 'prompt')
        self.write('response_item', {'type':'function_call', 'name':'exec_command', 'call_id':'a',
                                     'arguments':json.dumps({'cmd':'pytest'})})
        self.assertEqual(self.poll()[0]['kind'], 'running')
        self.write('event_msg', {'type':'token_count', 'info':{
            'total_token_usage':{'total_tokens':1234, 'input_tokens':1000, 'output_tokens':234},
            'last_token_usage':{'input_tokens':1000}, 'model_context_window':10000},
            'rate_limits':{'primary':{'used_percent':70,'window_minutes':300,'resets_at':self.now+1000},
                           'secondary':{'used_percent':12,'window_minutes':10080,'resets_at':self.now+2000}}})
        s = self.poll()[0]
        self.assertEqual(s['turn_tokens'], 1234)
        self.assertEqual(s['context_pct'], 10)
        self.assertEqual(self.reader.quota['windows'][0]['used'], 70)
        self.write('event_msg', {'type':'task_complete', 'turn_id':'1', 'last_agent_message':'ok'})
        s = self.poll()[0]
        self.assertEqual(s['event'], 'done')
        self.assertIsNone(s['turn_started_at'])
        self.write('event_msg', {'type':'task_started', 'turn_id':'2'})
        self.assertEqual(self.poll()[0]['turn_tokens'], 0)

    def test_partial_line_waits_for_newline(self):
        self.poll()
        line = json.dumps({'timestamp':datetime.datetime.now(datetime.timezone.utc).isoformat(),
                           'type':'event_msg','payload':{'type':'task_started','turn_id':'p'}})
        cut = len(line)//2
        with self.path.open('a') as f: f.write(line[:cut])
        self.assertEqual(self.poll()[0]['state'], 'idle')
        with self.path.open('a') as f: f.write(line[cut:] + '\n')
        self.assertEqual(self.poll()[0]['state'], 'thinking')

    def test_guardian_subagents_never_become_user_sessions(self):
        self.path.write_text('')
        self.write('session_meta', {'id':'guardian', 'source':{'subagent':{'other':'guardian'}}})
        self.write('event_msg', {'type':'task_started', 'turn_id':'g'})
        self.assertEqual(self.poll(), [])
        self.write('event_msg', {'type':'task_complete', 'turn_id':'g'})
        self.assertEqual(self.poll(), [])

    def test_truncate_recovers_without_replaying_old_event(self):
        self.poll()
        self.write('event_msg', {'type':'task_started','turn_id':'1'})
        self.poll()
        self.path.write_text('')
        self.write('session_meta', {'id':'abc','source':'cli'})
        s = self.poll()[0]
        self.assertEqual(s['state'], 'idle')
        self.assertIsNone(s['event'])

    def test_question_clears_when_its_answer_arrives(self):
        self.poll()
        self.write('response_item', {'type':'function_call','name':'request_user_input','call_id':'q','arguments':'{}'})
        self.assertEqual(self.poll()[0]['state'], 'waiting')
        self.write('response_item', {'type':'function_call_output','call_id':'q','output':'answer'})
        self.assertEqual(self.poll()[0]['state'], 'thinking')

    def test_interrupt_clears_working(self):
        self.poll()
        self.write('event_msg', {'type':'task_started','turn_id':'1'})
        self.poll()
        self.write('event_msg', {'type':'turn_aborted','turn_id':'1'})
        self.assertEqual(self.poll()[0]['state'], 'idle')

    def test_malformed_line_does_not_stop_reader(self):
        with self.path.open('a') as f: f.write('invalid json\n')
        self.write('event_msg', {'type':'task_started','turn_id':'1'})
        self.assertEqual(self.poll()[0]['state'], 'thinking')

    def test_code_mode_classifies_nested_tools_without_executing(self):
        self.assertEqual(tool_description('exec','text(await tools.exec_command({cmd:"test"}))')[0], 'running')
        self.assertEqual(tool_description('exec','text(await tools.apply_patch("patch"))')[0], 'working')
        self.assertNotEqual(tool_description('request_user_input_async','{}')[0], 'waiting')

    def test_unknown_quota_does_not_mean_zero(self):
        self.assertIsNone(normalize_limits({}, self.now))
        self.assertIsNone(normalize_limits(None, self.now))

    def test_account_rpc_uses_codex_bucket_and_camelcase(self):
        raw = {'rateLimits': {'limitId': 'premium', 'primary': {'usedPercent': 99}},
               'rateLimitsByLimitId': {'codex': {'limitId': 'codex', 'planType': 'plus',
                   'primary': {'usedPercent': 12, 'windowDurationMins': 300, 'resetsAt': self.now + 500},
                   'secondary': {'usedPercent': 34, 'windowDurationMins': 10080}}}}
        q = normalize_limits(raw, self.now, source='codex_account')
        self.assertEqual(q['source'], 'codex_account')
        self.assertEqual(q['plan'], 'plus')
        self.assertEqual([w['used'] for w in q['windows']], [12, 34])
        self.assertEqual(q['windows'][0]['resets_at'], self.now + 500)

    def test_sparse_update_preserves_weekly_observation_age(self):
        previous = normalize_limits({'primary': {'used_percent': 10},
                                     'secondary': {'used_percent': 20}, 'plan_type': 'plus'}, self.now)
        q = normalize_limits({'primary': {'used_percent': 30}, 'secondary': None,
                              'plan_type': None}, self.now + 600, previous)
        self.assertEqual(q['plan'], 'plus')
        self.assertEqual(q['windows'][1]['used'], 20)
        self.assertEqual(q['windows'][1]['fetched_at'], self.now)
        self.assertEqual(q['windows'][0]['fetched_at'], self.now + 600)

    def test_other_bucket_and_invalid_numbers_do_not_replace_codex(self):
        self.assertIsNone(normalize_limits({'limit_id': 'premium',
                                           'primary': {'used_percent': 100}}, self.now))
        self.assertIsNone(normalize_limits({'primary': {'used_percent': float('nan')}}, self.now))
        self.assertIsNone(normalize_limits({'primary': {'used_percent': 10,
                                                        'resets_at': float('inf')}}, self.now))

    def test_desktop_file_changes_map(self):
        self.poll()
        self.write('event_msg', {'type':'item_completed', 'item':{'type':'FileChange',
                   'changes':{'D:/file.py':{'type':'update','unified_diff':'example'}}}})
        self.assertEqual(self.poll()[0]['changed'], ['D:/file.py'])

    def test_token_usage_record_does_not_double_count_and_restores_turn(self):
        self.write('token_usage_record', {'thread_token_usage':{'total_tokens':5000},
                                          'turn_token_usage':{'total_tokens':1200}})
        self.write('event_msg', {'type':'token_count', 'info':{'total_token_usage':{'total_tokens':5000}}})
        state = self.poll()[0]
        self.assertEqual(state['turn_tokens'], 1200)
        self.assertEqual(state['tokens']['total_tokens'], 5000)

    def test_claude_lifecycle_still_works(self):
        t = SessionTracker()
        def apply(ev, **kw):
            return t.apply(dict(session_id='abc', hook_event_name=ev, **kw), self.now)
        apply('SessionStart', cwd='D:/test')
        apply('UserPromptSubmit', prompt='test')
        self.assertEqual(t.sessions['abc'].state, 'thinking')
        apply('PreToolUse', tool_name='Bash', tool_input={'command':'pytest'})
        self.assertEqual(t.display(), 'running')
        apply('PermissionRequest', tool_name='Bash', tool_input={})
        self.assertEqual(t.display(), 'waiting')
        apply('PostToolUse', tool_name='Bash')
        apply('Stop', last_assistant_message='ok')
        self.assertTrue(t.sessions['abc'].unseen)
        self.assertEqual(t.snapshot()[0]['provider'], 'claude')

    def test_removed_transcript_removes_session_from_live_view(self):
        self.poll()
        self.path.unlink()
        self.assertEqual(self.poll(),[{'id':'codex:abc','removed':True}])


class CodexQuotaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = patch('petapp.codex.load_json', return_value=None)
        self.cache.start()
        self.save = patch('petapp.codex.save_json').start()
        self.monitor = CodexMonitor(Path(self.tmp.name))
        self.transport = patch('petapp.codex_rpc.CodexTransport').start().return_value

    def tearDown(self):
        patch.stopall()
        self.tmp.cleanup()

    def test_account_query_updates_both_bars_and_closes_connection(self):
        self.transport.read_rate_limits.return_value = {'rateLimits': {
            'limitId': 'codex', 'primary': {'usedPercent': 23}, 'secondary': {'usedPercent': 45}}}
        self.assertTrue(self.monitor._fetch_quota())
        self.assertEqual(self.monitor.window('five_hour')['used'], 23)
        self.assertEqual(self.monitor.window('seven_day')['used'], 45)
        self.assertEqual(self.monitor.quota['source'], 'codex_account')
        self.transport.close.assert_called_once()
        self.assertFalse(self.monitor.quota_refreshing)

    def test_query_failure_retains_cached_values_and_reports_error(self):
        old = normalize_limits({'primary': {'used_percent': 40}}, time.time() - 1000)
        self.monitor.quota = old
        self.transport.read_rate_limits.side_effect = RuntimeError('offline')
        self.assertFalse(self.monitor._fetch_quota())
        self.assertIs(self.monitor.quota, old)
        self.assertIn('offline', self.monitor.quota_error)
        self.assertTrue(self.monitor.window('five_hour')['stale'])
        self.assertIn('待更新', self.monitor.brief())
        self.transport.close.assert_called_once()

    def test_empty_reply_never_invents_full_allowance(self):
        self.transport.read_rate_limits.return_value = {'rateLimits': {'primary': None, 'secondary': None}}
        self.assertFalse(self.monitor._fetch_quota())
        self.assertIsNone(self.monitor.window('five_hour'))

    def test_older_transcript_cannot_overwrite_account_result(self):
        latest = normalize_limits({'primary': {'used_percent': 60}}, 2000, source='codex_account')
        self.monitor._accept_quota(latest)
        self.monitor._accept_quota(normalize_limits({'primary': {'used_percent': 10}}, 1000))
        self.assertEqual(self.monitor.quota['windows'][0]['used'], 60)

    def test_sparse_log_cannot_regress_newer_weekly_account_value(self):
        account = normalize_limits({'primary': {'used_percent': 30},
                                    'secondary': {'used_percent': 40}}, 2000, source='codex_account')
        stale = normalize_limits({'primary': {'used_percent': 10},
                                  'secondary': {'used_percent': 20}}, 1000)
        self.monitor._accept_quota(account)
        log = normalize_limits({'primary': {'used_percent': 35}}, 2100, stale)
        self.monitor._accept_quota(log)
        self.assertEqual(self.monitor.window('five_hour')['used'], 35)
        self.assertEqual(self.monitor.window('seven_day')['used'], 40)
        self.assertEqual(self.monitor.window('seven_day')['fetched_at'], 2000)

    def test_refresh_wakes_account_worker_as_well_as_log_reader(self):
        self.monitor.refresh_quota(force=True)
        self.assertTrue(self.monitor._quota_wake.is_set())
        self.assertTrue(self.monitor._wake.is_set())


if __name__ == '__main__':
    unittest.main()
