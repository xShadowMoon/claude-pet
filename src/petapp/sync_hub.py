# -*- coding: utf-8 -*-
"""多设备同步中心：别的电脑把用量汇总推过来，这台电脑合起来显示。

安全上的几条底线：
- 单独开一个端口（默认 47900），和审批用的本地事件服务完全分开。审批接口
  /permission 永远只在 127.0.0.1 上，同步中心上根本没有这个接口。
- 只接受局域网、Tailscale（100.64.0.0/10）和本机来的连接，公网地址直接拒绝。
- 每个请求都要带密钥（Authorization: Bearer <密钥>），密钥存在本机 data/ 里，不进 git。
- 只收数字：哪天、哪个模型、哪个项目文件夹名、token 数；会话标题对方可以选择不发。
  不收对话内容、代码和路径。

去重：每条回复用 message.id 的哈希当身份证，同一条回复不管从几台电脑报上来都只算一次，
本机已经算过的也不会再算。
"""

import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .common import data_path, day_key, load_json, save_json

DEFAULT_PORT = 47900
MAX_BODY = 4 << 20
ONLINE_S = 15 * 60            # 15 分钟内推过数据就算在线
KEEP_IDS_DAYS = 62            # 去重用的回复哈希留两个月；每日汇总永久保留
STORE_VERSION = 1
TAILSCALE = ipaddress.ip_network("100.64.0.0/10")


def id_hash(provider, message_id):
    """回复的身份证。上报器和同步中心用同一个算法，不传原始 id。"""
    raw = f"{provider}:{message_id}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def allowed_client(addr):
    """只放行本机、局域网、Tailscale、链路本地。"""
    try:
        ip = ipaddress.ip_address(str(addr).split("%")[0])
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    if ip.is_loopback or ip.is_link_local:
        return True
    if ip.version == 4 and ip in TAILSCALE:
        return True
    if ip.version == 6 and ip in ipaddress.ip_network("fd7a:115c:a1e0::/48"):   # Tailscale IPv6
        return True
    return bool(ip.is_private) and not ip.is_unspecified


def load_secret(create=True):
    path = data_path("sync_secret.txt")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read().strip()
            if text:
                return text
    except OSError:
        pass
    if not create:
        return ""
    return new_secret()


def new_secret():
    text = secrets.token_urlsafe(24)
    path = data_path("sync_secret.txt")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)
    return text


def local_addresses():
    """这台电脑能被别的电脑连到的地址：[(地址, "局域网"/"Tailscale")]。"""
    found = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.add(info[4][0])
    except OSError:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))          # 不会真的发包，只是让系统选一张网卡
        found.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        import psutil
        for addrs in psutil.net_if_addrs().values():
            for a in addrs:
                if a.family == socket.AF_INET:
                    found.add(a.address)
    except Exception:
        pass
    out = []
    for addr in sorted(found):
        ip = ipaddress.ip_address(addr)
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified:
            continue
        if ip in TAILSCALE:
            out.append((addr, "Tailscale"))
        elif ip.is_private:
            out.append((addr, "局域网"))
    out.sort(key=lambda x: (x[1] != "Tailscale", not x[0].startswith("192.168."), x[0]))
    return out


def _empty_day():
    return {"cost": 0.0, "in": 0, "out": 0, "cr": 0, "cw": 0, "msgs": 0, "unpriced": 0,
            "models": {}, "projects": {}}


class SyncStore:
    """别的电脑报上来的用量。存在 data/sync_store.json。

    devices: 设备 id -> {name, platform, first_seen, last_seen, days: {日期: 汇总}, codex: {日期: [...]}}
    ids:     回复哈希 -> [设备 id, 日期, in, out, cr, cw, 美元]，用来去重和"后来的行把数字补大"
    """

    def __init__(self, path=None, cost_fn=None):
        self.path = path or data_path("sync_store.json")
        self.cost_fn = cost_fn
        self.lock = threading.Lock()
        self.devices = {}
        self.ids = {}
        self.titles = {}
        data = load_json(self.path)
        if isinstance(data, dict) and data.get("v") == STORE_VERSION:
            self.devices = data.get("devices") or {}
            self.ids = data.get("ids") or {}
            self.titles = data.get("titles") or {}

    def save(self):
        with self.lock:
            edge = day_key(time.time() - KEEP_IDS_DAYS * 86400)
            self.ids = {k: v for k, v in self.ids.items() if v[1] >= edge}
            save_json(self.path, {"v": STORE_VERSION, "devices": self.devices, "ids": self.ids,
                                  "titles": self.titles})

    def _cost(self, model, tok, cw1h, speed):
        if self.cost_fn is None:
            return 0.0, False
        return self.cost_fn(model, tok, cw1h, speed)

    def ingest(self, payload, local_ids=None, now=None):
        """收一批上报。返回 {"accepted", "duplicates", "updated"}。

        local_ids：本机已经算过的回复哈希集合（本机优先，别的电脑报上来的同一条不再算）。
        """
        now = time.time() if now is None else now
        if not isinstance(payload, dict):
            raise ValueError("payload")
        dev_id = str(payload.get("device_id") or "")[:64]
        if not dev_id:
            raise ValueError("device_id")
        local_ids = local_ids or set()
        acc = dup = upd = 0
        with self.lock:
            dev = self.devices.setdefault(dev_id, {"first_seen": now, "days": {}, "codex": {}})
            dev["name"] = str(payload.get("name") or dev.get("name") or dev_id[:8])[:60]
            dev["platform"] = str(payload.get("platform") or "")[:30]
            dev["last_seen"] = now
            dev["agent_version"] = str(payload.get("version") or "")[:20]
            dev.setdefault("codex", {})
            for rec in payload.get("records") or []:
                r = self._record(rec)
                if r is None:
                    continue
                h = r["h"]
                if h in local_ids:
                    dup += 1
                    continue
                old = self.ids.get(h)
                if old is not None and old[0] != dev_id:
                    dup += 1                     # 别的电脑已经报过这一条
                    continue
                if r["provider"] == "codex":
                    acc, upd = self._add_codex(dev_id, dev, h, r, old, acc, upd)
                    continue
                cost, priced = self._cost(r["model"], r["tok"], r["cw1h"], r["speed"])
                if old is not None:
                    delta = [max(0, a - b) for a, b in zip(r["tok"], old[2:6])]
                    dcost = max(0.0, cost - old[6])
                    if not any(delta) and dcost <= 1e-12:
                        dup += 1
                        continue
                    self.ids[h] = [dev_id, old[1]] + [max(a, b) for a, b in zip(r["tok"], old[2:6])] + [max(cost, old[6])]
                    self._add(dev["days"], old[1], r, delta, dcost, 0, priced)
                    upd += 1
                    continue
                self.ids[h] = [dev_id, r["day"]] + list(r["tok"]) + [cost]
                self._add(dev["days"], r["day"], r, r["tok"], cost, 1, priced)
                acc += 1
            for sid, title in (payload.get("titles") or {}).items():
                if isinstance(title, str) and title.strip():
                    self.titles[str(sid)[:80]] = title.strip()[:80]
        return {"accepted": acc, "duplicates": dup, "updated": upd}

    @staticmethod
    def _record(rec):
        """上报的一条：{h, p, ts, m, proj, sid, t:[in,out,cr,cw], w1h, speed}。格式不对返回 None。"""
        if not isinstance(rec, dict):
            return None
        h = str(rec.get("h") or "")
        if not (8 <= len(h) <= 64):
            return None
        try:
            ts = float(rec.get("ts") or 0)
            tok = [max(0, int(x)) for x in list(rec.get("t") or [])[:4]]
        except (TypeError, ValueError):
            return None
        if len(tok) != 4 or ts <= 0:
            return None
        return {"h": h, "provider": "codex" if rec.get("p") == "codex" else "claude",
                "day": day_key(ts), "model": str(rec.get("m") or "")[:80],
                "project": str(rec.get("proj") or "")[:80], "sid": str(rec.get("sid") or "")[:80],
                "tok": tok, "cw1h": max(0, int(rec.get("w1h") or 0)), "speed": rec.get("speed")}

    @staticmethod
    def _add(days, day, r, tok, cost, msgs, priced):
        d = days.setdefault(day, _empty_day())
        inp, out, cr, cw = tok
        total = inp + out + cr + cw
        d["cost"] += cost
        d["in"] += inp
        d["out"] += out
        d["cr"] += cr
        d["cw"] += cw
        d["msgs"] += msgs
        if not priced:
            d["unpriced"] = d.get("unpriced", 0) + total
        from .usage import pretty_model
        m = d["models"].setdefault(pretty_model(r["model"]), [0.0, 0, 0])
        m[0] += cost
        m[1] += total
        m[2] += msgs
        if r["project"]:
            p = d["projects"].setdefault(r["project"], [0.0, 0])
            p[0] += cost
            p[1] += total

    def _add_codex(self, dev_id, dev, h, r, old, acc, upd):
        tok = r["tok"]                       # [in, out, cached, reasoning]
        if old is not None:
            delta = [max(0, a - b) for a, b in zip(tok, old[2:6])]
            if not any(delta):
                return acc, upd
            self.ids[h] = [old[0], old[1]] + [max(a, b) for a, b in zip(tok, old[2:6])] + [0.0]
            day, upd = old[1], upd + 1
        else:
            delta = tok
            self.ids[h] = [dev_id, r["day"]] + list(tok) + [0.0]
            day, acc = r["day"], acc + 1
        c = dev["codex"].setdefault(day, [0, 0, 0, 0, 0])
        for i in range(4):
            c[i] += delta[i]
        c[4] += 0 if old is not None else 1
        return acc, upd

    # ---------------- 给界面用 ----------------

    def device_rows(self, ndays=(1, 7, 30), now=None):
        """每台设备：名字、最后同步时间、在线吗、近 N 天 token 和美元。"""
        import datetime
        now = time.time() if now is None else now
        today = datetime.date.fromtimestamp(now)
        rows = []
        with self.lock:
            for dev_id, dev in self.devices.items():
                row = {"id": dev_id, "name": dev.get("name") or dev_id[:8], "platform": dev.get("platform"),
                       "last_seen": dev.get("last_seen") or 0,
                       "online": now - (dev.get("last_seen") or 0) < ONLINE_S}
                for n in ndays:
                    keys = {(today - datetime.timedelta(days=i)).isoformat() for i in range(n)}
                    tok = cost = unpriced = 0
                    for day, d in dev.get("days", {}).items():
                        if day in keys:
                            tok += d["in"] + d["out"] + d["cr"] + d["cw"]
                            cost += d["cost"]
                            unpriced += d.get("unpriced", 0)
                    ctok = sum(v[0] + v[1] for day, v in dev.get("codex", {}).items() if day in keys)
                    row[f"r{n}"] = {"tokens": tok, "cost": cost, "unpriced": unpriced, "codex_tokens": ctok}
                rows.append(row)
        rows.sort(key=lambda r: -r["last_seen"])
        return rows

    def remote_days(self):
        """所有别的电脑按天合起来的 Claude 汇总（给统计页"包括别的电脑"用）。"""
        out = {}
        with self.lock:
            for dev in self.devices.values():
                for day, d in dev.get("days", {}).items():
                    o = out.setdefault(day, _empty_day())
                    for f in ("cost", "in", "out", "cr", "cw", "msgs", "unpriced"):
                        o[f] += d.get(f, 0)
                    for name, v in d.get("models", {}).items():
                        m = o["models"].setdefault(name, [0.0, 0, 0])
                        for i in range(3):
                            m[i] += v[i]
                    for name, v in d.get("projects", {}).items():
                        p = o["projects"].setdefault(name, [0.0, 0])
                        p[0] += v[0]
                        p[1] += v[1]
        return out

    def window_usage(self, start):
        """别的电脑在某个时间点之后用了多少（按天粗算，给额度预测参考）。"""
        edge = day_key(start)
        tok = cost = 0
        with self.lock:
            for dev in self.devices.values():
                for day, d in dev.get("days", {}).items():
                    if day >= edge:
                        tok += d["in"] + d["out"] + d["cr"] + d["cw"]
                        cost += d["cost"]
        return [tok, cost]


# ---------------------------------------------------------------------------
# HTTP 服务
# ---------------------------------------------------------------------------

class _Handler(BaseHTTPRequestHandler):
    server_version = "claude-pet-hub"

    def log_message(self, *args):
        pass

    def _reply(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _allowed(self):
        if not allowed_client(self.client_address[0]):
            self._reply(403, {"ok": False, "error": "只接受局域网和 Tailscale 的连接"})
            return False
        return True

    def _authed(self):
        auth = self.headers.get("Authorization") or ""
        given = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        want = self.server.hub.secret
        if not want or not given or not hmac.compare_digest(given.encode(), want.encode()):
            self._reply(401, {"ok": False, "error": "密钥不对"})
            return False
        return True

    def do_GET(self):
        if not self._allowed():
            return
        if self.path.split("?")[0] == "/api/health":
            self._reply(200, {"ok": True, "app": "claude-pet-hub"})
            return
        self._reply(404, {"ok": False})

    def do_POST(self):
        if not self._allowed():
            return
        if self.path.split("?")[0] != "/api/ingest":
            self._reply(404, {"ok": False})
            return
        if not self._authed():
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            self._reply(413, {"ok": False, "error": "数据太大"})
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            result = self.server.hub.ingest(payload)
        except (ValueError, UnicodeDecodeError):
            self._reply(400, {"ok": False, "error": "格式不对"})
            return
        self._reply(200, {"ok": True, **result})


class SyncHub:
    """同步中心服务。start() 后在后台线程里跑；收到数据调用 on_change（在后台线程里）。"""

    def __init__(self, store=None, port=DEFAULT_PORT, local_ids_fn=None, on_change=None, host="0.0.0.0"):
        self.store = store or SyncStore()
        self.port = port
        self.host = host
        self.secret = ""
        self.local_ids_fn = local_ids_fn
        self.on_change = on_change
        self.httpd = None
        self.error = ""
        self._last_save = 0.0

    def start(self):
        self.secret = load_secret(create=True)
        try:
            httpd = ThreadingHTTPServer((self.host, self.port), _Handler)
        except OSError as err:
            self.error = f"端口 {self.port} 打不开（{err.__class__.__name__}），可能被占用了"
            return False
        httpd.daemon_threads = True
        httpd.hub = self
        self.httpd = httpd
        self.port = httpd.server_address[1]
        self.error = ""
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        return True

    def stop(self):
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None
        self.store.save()

    @property
    def running(self):
        return self.httpd is not None

    def rotate_secret(self):
        self.secret = new_secret()
        return self.secret

    def ingest(self, payload):
        local = set()
        if self.local_ids_fn:
            try:
                local = self.local_ids_fn()
            except Exception:
                local = set()
        result = self.store.ingest(payload, local)
        if time.time() - self._last_save > 30:
            self.store.save()
            self._last_save = time.time()
        if self.on_change:
            try:
                self.on_change()
            except Exception:
                pass
        return result
