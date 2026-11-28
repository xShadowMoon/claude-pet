# -*- coding: utf-8 -*-
"""向本机 Codex 查账户额度：起一个 codex app-server，只发 account/rateLimits/read。

不开对话、不跑模型、不发通知（-c notify=[]）。原来放在 Mini 的 chat.py 里，
Mini 删掉后单独留下这一部分。
"""
from collections import deque
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading

import psutil

from . import __version__


def cli_path(provider):
    explicit = os.environ.get('CLAUDE_PET_' + provider.upper() + '_BIN')
    if explicit and Path(explicit).is_file():
        return explicit
    found = shutil.which(provider + '.exe' if os.name == 'nt' else provider)
    if found:
        return found
    home = Path.home()
    candidates = [home / '.local' / 'bin' / (provider + ('.exe' if os.name == 'nt' else ''))]
    if provider == 'codex' and os.name == 'nt':
        base = Path(os.environ.get('LOCALAPPDATA') or home / 'AppData' / 'Local') / 'OpenAI' / 'Codex' / 'bin'
        candidates += sorted(base.glob('*/codex.exe'), key=lambda p:p.stat().st_mtime, reverse=True)
    for path in candidates:
        if path.is_file():
            return str(path)
    raise RuntimeError(f'没找到 {provider} 命令，请先安装并登录对应 CLI。')


def process_options(cwd):
    env = dict(os.environ)
    env.pop('CLAUDECODE', None)
    return dict(cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='replace',
                bufsize=1, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)


def stop_process(proc):
    """Stop this transport and only its descendants, never other assistant apps."""
    if proc is None or proc.poll() is not None:
        return
    try:
        parent = psutil.Process(proc.pid)
        children = parent.children(recursive=True)
        for child in reversed(children):
            try: child.terminate()
            except psutil.Error: pass
        parent.terminate()
        _, alive = psutil.wait_procs(children + [parent], timeout=1)
        for child in alive:
            try: child.kill()
            except psutil.Error: pass
    except psutil.Error:
        pass


class CodexTransport:
    def __init__(self, emit):
        self.emit = emit
        self.process = None
        self.thread_id = ''
        self.turn_id = ''
        self._counter = 0
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._pending = {}
        self._requests = {}
        self._items = {}
        self._stderr = deque(maxlen=25)
        self._cancel = threading.Event()
        self._closed = False
        self._in_turn = False
        self._finished = threading.Event()

    def _write(self, obj):
        with self._write_lock:
            if not self.process or self.process.poll() is not None:
                raise RuntimeError('Codex 本地连接已断开，请重试。')
            self.process.stdin.write(json.dumps(obj, ensure_ascii=False) + '\n')
            self.process.stdin.flush()

    def rpc(self, method, params, timeout=45):
        with self._lock:
            self._counter += 1
            rid = f'quota-{self._counter}'
            pending = {'event':threading.Event()}
            self._pending[rid] = pending
        try:
            self._write({'id':rid,'method':method,'params':params})
            if not pending['event'].wait(timeout):
                raise RuntimeError(f'Codex {method} 等待超时，请重试。')
            result = pending.get('reply') or {}
            if 'error' in result:
                raise RuntimeError(str((result['error'] or {}).get('message') or 'Codex 请求失败'))
            return result.get('result') or {}
        finally:
            with self._lock:
                self._pending.pop(rid, None)

    def _connect(self, cwd, *, quota_only=False):
        if self.process and self.process.poll() is None:
            return
        command = [cli_path('codex')]
        if quota_only:
            command += ['-c', 'notify=[]']
        self.process = subprocess.Popen(command + ['app-server'], **process_options(cwd))
        proc = self.process
        threading.Thread(target=lambda:self._stderr.extend(proc.stderr), daemon=True).start()
        threading.Thread(target=self._read, args=(proc,), daemon=True).start()
        self.rpc('initialize', {'clientInfo':{'name':'claude_pet_quota','title':'Claude Pet','version':__version__},
                                'capabilities':{'experimentalApi':True}}, timeout=15 if quota_only else 45)
        self._write({'method':'initialized','params':{}})
        self.thread_id = ''

    def read_rate_limits(self, cwd):
        """Only account reads: no conversation, model turn, or completion toast."""
        self._connect(cwd, quota_only=True)
        return self.rpc('account/rateLimits/read', {}, timeout=20)

    def _read(self, proc):
        try:
            for line in proc.stdout:
                try: obj = json.loads(line)
                except ValueError: continue
                self.handle(obj)
        finally:
            with self._lock:
                for pending in self._pending.values():
                    pending['reply'] = {'error':{'message':'Codex 本地进程已退出。'}}
                    pending['event'].set()
            if not self._closed and self._in_turn:
                self._in_turn = False
                if self._cancel.is_set():
                    self.emit('done', {'status':'interrupted'})
                else:
                    self.emit('error', {'text':''.join(self._stderr)[-1500:] or 'Codex 本地连接断开，请重试。'})
            self._finished.set()

    def handle(self, obj):
        """只认对自己请求的回复；服务端发来的其它请求一律拒绝，不替你批准任何东西。"""
        if 'id' in obj and 'method' not in obj:
            with self._lock:
                pending = self._pending.get(obj['id'])
                if pending:
                    pending['reply'] = obj
                    pending['event'].set()
            return
        if 'id' in obj:
            self._write({'id': obj['id'], 'error': {'code': -32601, 'message': 'quota-only client'}})

    def close(self):
        self._closed = True
        self._cancel.set()
        stop_process(self.process)
