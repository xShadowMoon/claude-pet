# -*- coding: utf-8 -*-
"""轻量上报器：在另一台电脑上运行，把那台电脑的 Claude Code / Codex 用量推给桌宠的同步中心。

只用 Python 自带的库，不需要装 PySide6，也不需要桌宠在这台电脑上运行。

会发出去的：每条回复的 哈希身份证、时间、模型名、项目文件夹名（只有最后一级名字）、
token 数；还有会话标题（可以在配置里关掉）。
不会发出去的：对话内容、代码、文件路径、登录令牌。

用法（详细步骤见 README 的「多设备用量」一节）：
    python agent.py                 第一次运行会问同步中心地址和密钥，然后一直跑
    python agent.py --once          只推一次就退出
    python agent.py --setup         重新填地址和密钥
    python agent.py --no-titles     这次不发会话标题（想永久关掉，改配置里的 send_titles）
"""

import argparse
import glob
import hashlib
import json
import os
import platform
import socket
import sys
import time
import urllib.error
import urllib.request
import uuid

VERSION = "1.0"
def _resolve_here():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    pkg_parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.dirname(pkg_parent) if os.path.basename(pkg_parent) == "src" else pkg_parent


HERE = _resolve_here()
CONFIG_PATH = os.path.join(HERE, "data", "agent_config.json")
STATE_PATH = os.path.join(HERE, "data", "agent_state.json")
DEFAULT_PORT = 47900
DEFAULT_INTERVAL = 300
BATCH = 4000
KEEP_DAYS = 62

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def log(text):
    print(time.strftime("[%H:%M:%S] ") + text, flush=True)


def id_hash(provider, message_id):
    # 和 petapp/sync_hub.py 里的算法必须一样
    return hashlib.sha256(f"{provider}:{message_id}".encode("utf-8")).hexdigest()[:24]


def load_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def parse_iso(text):
    import datetime
    if not text:
        return None
    try:
        return datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# 去哪找记录
# ---------------------------------------------------------------------------

def codex_tokens(u):
    """Codex 的用量字典 -> [输入, 输出, 其中缓存, 其中思考]。"""
    u = u if isinstance(u, dict) else {}
    inp = max(0, int(u.get("input_tokens") or 0))
    out = max(0, int(u.get("output_tokens") or 0))
    return [inp, out, min(inp, max(0, int(u.get("cached_input_tokens") or 0))),
            min(out, max(0, int(u.get("reasoning_output_tokens") or 0)))]


def claude_roots():
    """命令行版和桌面版 Claude 的对话记录文件夹。"""
    home = os.path.expanduser("~")
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude")
    roots = [os.path.join(config, "projects")]
    for app in (os.path.join(home, "AppData", "Roaming", "Claude"),
                os.path.join(home, "Library", "Application Support", "Claude"),
                os.path.join(home, ".config", "Claude")):
        for kind in ("claude-code-sessions", "local-agent-mode-sessions"):
            base = os.path.join(app, kind)
            if os.path.isdir(base):
                roots += glob.glob(os.path.join(base, "**", ".claude", "projects"), recursive=True)
                roots += glob.glob(os.path.join(base, "**", ".claude", "transcripts"), recursive=True)
    return [r for r in roots if os.path.isdir(r)]


def codex_root():
    return os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")


# ---------------------------------------------------------------------------
# 读记录（只读新增部分）
# ---------------------------------------------------------------------------

class Scanner:
    def __init__(self, state, send_titles=True):
        self.files = state.setdefault("files", {})
        self.pending = state.setdefault("pending", {})    # 哈希 -> 记录，等推送成功再删
        self.sent = state.setdefault("sent", {})          # 哈希 -> [tokens..., 日期]，推过的
        self.titles = state.setdefault("titles", {})
        self.title_sent = state.setdefault("title_sent", {})
        self.send_titles = send_titles

    def scan(self):
        new = 0
        for root in claude_roots():
            for path in glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True):
                new += self._file(path, self._claude_line)
        croot = codex_root()
        for folder in ("sessions", "archived_sessions"):
            for path in glob.glob(os.path.join(croot, folder, "**", "*.jsonl"), recursive=True):
                new += self._file(path, self._codex_line)
        return new

    def _file(self, path, handler):
        key = os.path.normcase(os.path.abspath(path))
        info = self.files.setdefault(key, {"pos": 0})
        try:
            size = os.path.getsize(path)
            mtime = os.path.getmtime(path)
        except OSError:
            return 0
        pos = int(info.get("pos") or 0)
        if size < pos:
            pos = 0
        if size == pos:
            return 0
        if pos == 0 and mtime < time.time() - KEEP_DAYS * 86400:
            info["pos"] = size                # 太老的不补报
            return 0
        new = 0
        try:
            with open(path, "rb") as fh:
                fh.seek(pos)
                while True:
                    line = fh.readline()
                    if not line or not line.endswith(b"\n"):
                        break
                    pos = fh.tell()
                    try:
                        o = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(o, dict):
                        new += handler(o, info)
        except OSError:
            pass
        info["pos"] = pos
        return new

    def _put(self, rec):
        h = rec["h"]
        old = self.pending.get(h) or {}
        sent = self.sent.get(h)
        tok = rec["t"]
        if old:
            tok = [max(a, b) for a, b in zip(tok, old["t"])]
            rec = dict(rec, t=tok, w1h=max(rec.get("w1h", 0), old.get("w1h", 0)))
        if sent and all(a <= b for a, b in zip(tok, sent[:4])):
            return 0                          # 推过了，数字也没变大
        self.pending[h] = rec
        return 0 if old else 1

    def _claude_line(self, o, info):
        typ = o.get("type")
        if typ in ("custom-title", "ai-title"):
            sid = o.get("sessionId")
            title = o.get("customTitle") if typ == "custom-title" else o.get("aiTitle")
            if sid and title and (typ == "custom-title" or sid not in self.titles):
                self.titles[sid] = str(title).strip()[:80]
            return 0
        if typ != "assistant":
            return 0
        msg = o.get("message") or {}
        usage = msg.get("usage")
        model = str(msg.get("model") or "")
        if not isinstance(usage, dict) or model.startswith("<"):
            return 0
        mid = msg.get("id") or o.get("requestId")
        if not mid:
            return 0
        cw = int(usage.get("cache_creation_input_tokens") or 0)
        w1h = int((usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0)
        cwd = str(o.get("cwd") or "").replace("\\", "/").rstrip("/")
        rec = {"h": id_hash("claude", mid), "p": "claude",
               "ts": parse_iso(o.get("timestamp")) or time.time(), "m": model,
               "proj": cwd.rsplit("/", 1)[-1] if cwd else "", "sid": o.get("sessionId") or "",
               "t": [int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0),
                     int(usage.get("cache_read_input_tokens") or 0), cw],
               "w1h": w1h, "speed": usage.get("speed")}
        return self._put(rec)

    def _codex_line(self, o, info):
        p = o.get("payload")
        if not isinstance(p, dict):
            return 0
        typ = o.get("type")
        if typ == "session_meta":
            info["sid"] = p.get("id") or info.get("sid") or ""
            cwd = str(p.get("cwd") or "").replace("\\", "/").rstrip("/")
            info["proj"] = cwd.rsplit("/", 1)[-1] if cwd else ""
            return 0
        if typ == "turn_context":
            info["model"] = p.get("model") or info.get("model") or ""
            return 0
        if typ == "token_usage_record" and isinstance(p.get("usage"), dict):
            # 新格式：每次请求一条，带 response_id
            total = codex_tokens(p.get("thread_token_usage")) if isinstance(p.get("thread_token_usage"), dict) else None
            if total is not None:
                prev = info.get("prev") or [0, 0, 0, 0]
                if sum(total[:2]) and sum(total[:2]) <= sum(prev[:2]):
                    return 0                  # 同一次请求已经按旧格式 token_count 算过了
                info["prev"] = total
            else:
                prev = info.get("prev") or [0, 0, 0, 0]
                info["prev"] = [a + b for a, b in zip(prev, codex_tokens(p["usage"]))]
            key = p.get("response_id") or ("line:" + hashlib.sha256(
                json.dumps(o, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest())
            return self._codex_rec(key, o, info, codex_tokens(p["usage"]))
        if typ == "event_msg" and p.get("type") == "token_count":
            # 旧格式：event_msg / token_count，info.last_token_usage 是这一次请求，
            # total_token_usage 是累计数，用累计数判断这一次是不是已经算过
            data = p.get("info") or {}
            if not isinstance(data, dict):
                return 0
            total = data.get("total_token_usage")
            last = data.get("last_token_usage")
            prev = info.get("prev") or [0, 0, 0, 0]
            if isinstance(total, dict):
                cur = codex_tokens(total)
                if sum(cur[:2]) < sum(prev[:2]):
                    prev = [0, 0, 0, 0]       # Codex 重启后累计数会从头算
                if sum(cur[:2]) <= sum(prev[:2]):
                    return 0                  # 累计数没变，是重复的快照或者新格式已经算过
                info["prev"] = cur
                vals = codex_tokens(last) if isinstance(last, dict) else [max(0, a - b) for a, b in zip(cur, prev)]
                mark = [o.get("timestamp"), cur]
            elif isinstance(last, dict):
                if info.get("prev"):
                    return 0                  # 没有累计数没法和新格式对账，宁可少算不重复算
                vals = codex_tokens(last)
                mark = [o.get("timestamp"), vals]
            else:
                return 0
            if not sum(vals[:2]):
                return 0
            key = "legacy:" + hashlib.sha256(json.dumps(mark, separators=(",", ":")).encode("utf-8")).hexdigest()
            return self._codex_rec(key, o, info, vals)
        return 0

    def _codex_rec(self, key, o, info, vals):
        rec = {"h": id_hash("codex", key), "p": "codex",
               "ts": parse_iso(o.get("timestamp")) or time.time(), "m": info.get("model") or "",
               "proj": info.get("proj") or "", "sid": info.get("sid") or "", "t": vals}
        return self._put(rec)

    def batch(self):
        recs = list(self.pending.values())[:BATCH]
        titles = {}
        if self.send_titles:
            titles = {k: v for k, v in self.titles.items() if self.title_sent.get(k) != v}
        return recs, titles

    def acked(self, recs, titles):
        day = time.strftime("%Y-%m-%d")
        for r in recs:
            cur = self.pending.get(r["h"])
            if cur is not None and cur["t"] == r["t"]:
                del self.pending[r["h"]]
            self.sent[r["h"]] = list(r["t"]) + [day]
        self.title_sent.update(titles)

    def prune(self):
        edge = time.strftime("%Y-%m-%d", time.localtime(time.time() - KEEP_DAYS * 86400))
        for h in [h for h, v in self.sent.items() if v[-1] < edge]:
            del self.sent[h]


# ---------------------------------------------------------------------------
# 推送
# ---------------------------------------------------------------------------

# 同步中心在局域网 / Tailscale 里，不走系统代理（很多代理软件会把局域网地址也转出去，结果连不上）
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def push(cfg, recs, titles, opener=None):
    opener = opener or _DIRECT.open
    body = json.dumps({"device_id": cfg["device_id"], "name": cfg.get("name") or socket.gethostname(),
                       "platform": platform.system(), "version": VERSION,
                       "records": recs, "titles": titles}).encode("utf-8")
    url = cfg["hub"].rstrip("/") + "/api/ingest"
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + cfg["secret"]})
    with opener(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def normalize_hub(text):
    text = str(text or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = "http://" + text
    host = text.split("://", 1)[1].split("/", 1)[0]
    if ":" not in host.split("]")[-1]:
        text = text.split("://", 1)[0] + "://" + host + f":{DEFAULT_PORT}"
    return text.rstrip("/")


def parse_pairing_text(text):
    """解析主电脑复制的一键配对码（如 `http://192.168.1.48:47900 | <密钥>`），返回 (hub, secret)。"""
    raw = str(text or "").strip()
    if not raw:
        return "", ""
    if "|" in raw:
        parts = [p.strip() for p in raw.split("|", 1)]
        if len(parts) == 2 and parts[0] and parts[1]:
            return normalize_hub(parts[0]), parts[1]
    parts = raw.split()
    if len(parts) == 2 and (":" in parts[0] or "." in parts[0]):
        return normalize_hub(parts[0]), parts[1]
    return "", ""


def load_config(path=None):
    target = path or CONFIG_PATH
    cfg = load_json(target, {}) or {}
    return cfg if isinstance(cfg, dict) else {}


def save_config(hub, secret, name="", enabled=True, send_titles=True, interval=DEFAULT_INTERVAL, path=None):
    target = path or CONFIG_PATH
    cfg = load_config(target)
    cfg["hub"] = normalize_hub(hub)
    cfg["secret"] = str(secret or "").strip()
    cfg["name"] = str(name or "").strip() or socket.gethostname()
    cfg["enabled"] = bool(enabled)
    cfg["send_titles"] = bool(send_titles)
    cfg["interval"] = max(60, int(interval or DEFAULT_INTERVAL))
    cfg.setdefault("device_id", uuid.uuid4().hex)
    save_json(target, cfg)
    return cfg


def test_connection(hub, secret, name="", opener=None):
    """向主电脑同步中心发一次空心跳校验地址与密钥，返回 (ok, 中文提示)。"""
    norm = normalize_hub(hub)
    sec = str(secret or "").strip()
    if not norm:
        return False, "请先填写主电脑地址（如 192.168.1.48:47900）"
    if not sec:
        return False, "请先填写同步密钥"
    cfg = {
        "hub": norm,
        "secret": sec,
        "name": str(name or "").strip() or socket.gethostname(),
        "device_id": load_config().get("device_id") or uuid.uuid4().hex,
    }
    try:
        res = push(cfg, [], {}, opener=opener)
        if res.get("ok"):
            return True, f"连接成功！已联通主电脑（{norm}）"
        return False, str(res.get("error") or "同步中心拒绝了请求")
    except urllib.error.HTTPError as err:
        if err.code == 401:
            return False, "密钥不对，请核对主电脑上的同步密钥"
        if err.code == 403:
            return False, "同步中心拒绝了：仅接受同一局域网或 Tailscale 的连接"
        return False, f"同步中心返回错误（HTTP {err.code}）"
    except (urllib.error.URLError, OSError, RuntimeError, ValueError) as err:
        return False, f"连不上主电脑（{err.__class__.__name__}），请确认主电脑已开同步中心且防火墙已放行 47900 端口"


def setup(cfg):
    print("第一次运行，填两样东西（在主电脑上：面板 ⇄ 多设备页 → 开启同步中心 → 复制配对码）")
    hub = input("同步中心地址（比如 100.101.102.103 或 192.168.1.20）：").strip()
    secret = input("密钥：").strip()
    name = input(f"给这台电脑起个名字（直接回车用 {socket.gethostname()}）：").strip()
    cfg["hub"] = normalize_hub(hub)
    cfg["secret"] = secret
    cfg["name"] = name or socket.gethostname()
    cfg["enabled"] = True
    cfg.setdefault("send_titles", True)
    cfg.setdefault("interval", DEFAULT_INTERVAL)
    cfg.setdefault("device_id", uuid.uuid4().hex)
    save_json(CONFIG_PATH, cfg)
    print("已保存到 data/agent_config.json。")
    return cfg


def run_once(cfg, scanner, state, opener=None, state_path=None):
    sp = state_path or STATE_PATH
    new = scanner.scan()
    sent = 0
    while True:
        recs, titles = scanner.batch()
        if not recs and not titles:
            break
        result = push(cfg, recs, titles, opener)
        if not result.get("ok"):
            raise RuntimeError(result.get("error") or "同步中心拒绝了")
        scanner.acked(recs, titles)
        sent += len(recs)
        save_json(sp, state)
        if len(recs) < BATCH:
            break
    scanner.prune()
    save_json(sp, state)
    return new, sent


class AgentWorker:
    """内置后台多设备上报线程：应用内一键配置即可自动定时向主电脑推送用量，无需另开黑框。"""

    def __init__(self, on_status=None, config_path=None, state_path=None, opener=None):
        import threading
        self._threading = threading
        self._on_status = on_status
        self._config_path = config_path or CONFIG_PATH
        self._state_path = state_path or STATE_PATH
        self._opener = opener
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None
        self._lock = threading.Lock()
        self._state_info = {
            "running": False,
            "state": "idle",        # idle / syncing / ok / error
            "message": "未开启",
            "last_ok": 0.0,
            "last_sent": 0,
            "hub": "",
        }

    def status(self):
        with self._lock:
            return dict(self._state_info)

    def _emit(self, **patch):
        with self._lock:
            self._state_info.update(patch)
            snap = dict(self._state_info)
        if callable(self._on_status):
            try:
                self._on_status(snap)
            except Exception:
                pass

    @property
    def running(self):
        return bool(self._thread is not None and self._thread.is_alive())

    def start(self, cfg=None):
        self.stop()
        conf = dict(cfg) if cfg is not None else load_config(self._config_path)
        if not conf.get("hub") or not conf.get("secret"):
            self._emit(running=False, state="idle", message="未填写地址或密钥", hub="")
            return False
        conf.setdefault("device_id", uuid.uuid4().hex)
        self._stop.clear()
        self._wake.clear()
        self._emit(running=True, state="syncing", message="正在连接主电脑…", hub=conf.get("hub") or "")
        self._thread = self._threading.Thread(target=self._loop, args=(conf,), daemon=True)
        self._thread.start()
        return True

    def stop(self):
        self._stop.set()
        self._wake.set()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=2.0)
        self._thread = None
        self._emit(running=False, state="idle", message="已停止上报")

    def trigger_now(self):
        if self.running:
            self._wake.set()
            return True
        return False

    def _loop(self, cfg):
        state = load_json(self._state_path, {}) or {}
        scanner = Scanner(state, send_titles=bool(cfg.get("send_titles", True)))
        interval = max(60, int(cfg.get("interval") or DEFAULT_INTERVAL))
        wait = interval
        while not self._stop.is_set():
            self._wake.clear()
            self._emit(state="syncing", message="正在向主电脑同步…")
            try:
                new, sent = run_once(cfg, scanner, state, opener=self._opener, state_path=self._state_path)
                # 即使没有新记录，也发一次轻量心跳确保主电脑列表立即显示在线
                if sent == 0:
                    push(cfg, [], {}, opener=self._opener)
                now = time.time()
                detail = f"推送 {sent} 条" if sent else "数据已是最新"
                self._emit(state="ok", message=f"已同步（{detail}）", last_ok=now, last_sent=sent)
                wait = interval
            except urllib.error.HTTPError as err:
                if err.code == 401:
                    msg = "密钥不对，请核对主电脑密钥"
                elif err.code == 403:
                    msg = "被拒绝：仅支持局域网 / Tailscale"
                else:
                    msg = f"同步中心返回 HTTP {err.code}"
                self._emit(state="error", message=msg)
                wait = min(wait * 2, 1800)
            except (urllib.error.URLError, OSError, RuntimeError, ValueError) as err:
                self._emit(state="error", message=f"连不上主电脑（{err.__class__.__name__}），请检查地址与防火墙")
                wait = min(wait * 2, 1800)
            self._wake.wait(timeout=wait)


def main(argv=None):
    ap = argparse.ArgumentParser(description="把这台电脑的 Claude / Codex 用量推给桌宠同步中心")
    ap.add_argument("--once", action="store_true", help="只推一次")
    ap.add_argument("--setup", action="store_true", help="重新填地址和密钥")
    ap.add_argument("--no-titles", action="store_true", help="这次不发会话标题")
    args = ap.parse_args(argv)

    cfg = load_json(CONFIG_PATH, {}) or {}
    if args.setup or not cfg.get("hub") or not cfg.get("secret"):
        cfg = setup(cfg)
    cfg.setdefault("device_id", uuid.uuid4().hex)
    state = load_json(STATE_PATH, {}) or {}
    scanner = Scanner(state, send_titles=cfg.get("send_titles", True) and not args.no_titles)
    interval = max(60, int(cfg.get("interval") or DEFAULT_INTERVAL))
    wait = interval
    log(f"上报器启动，目标 {cfg['hub']}，每 {interval // 60} 分钟推一次。按 Ctrl+C 停止。")
    while True:
        try:
            new, sent = run_once(cfg, scanner, state)
            log(f"推送成功：新增 {new} 条，发出 {sent} 条")
            wait = interval
        except urllib.error.HTTPError as err:
            if err.code == 401:
                log("密钥不对。运行 tools\\agent.bat --setup 重新填。")
            elif err.code == 403:
                log("同步中心拒绝了：它只接受局域网 / Tailscale 的连接。")
            else:
                log(f"同步中心返回 {err.code}，稍后重试")
            wait = min(wait * 2, 3600)
        except (urllib.error.URLError, OSError, RuntimeError, ValueError) as err:
            log(f"连不上同步中心（{err.__class__.__name__}），{min(wait * 2, 3600) // 60} 分钟后重试。主电脑开着吗？")
            wait = min(wait * 2, 3600)
        if args.once:
            return 0
        try:
            time.sleep(wait)
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
