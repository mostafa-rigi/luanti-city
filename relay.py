#!/usr/bin/env python3
# Walter app request relay (2026-12-27).
# The Mini App POSTs {initData,text,needs_file,nonce,file_b64?} to /req
# open (sendData closed it). Walter polls /queue with a secret key and
# verifies the sender is a Gap member before queueing for the main brain.
# Everything else is proxied to lwproxy so the Luanti city keeps working.
import base64, hashlib, json, os, re, socket, threading, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", "8080"))
UPSTREAM = ("127.0.0.1", 8081)
DATA = os.environ.get("RELAY_DATA", "/data/app-relay")
QUEUE = os.path.join(DATA, "queue.jsonl")
RESULTS = os.path.join(DATA, "results")
REQUESTS = os.path.join(DATA, "requests")
APPFILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.html")
GAMEFILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "game.html")
KEYFILE = os.path.join(DATA, "queue-key.sha256")
os.makedirs(RESULTS, exist_ok=True)
os.makedirs(REQUESTS, exist_ok=True)
lock = threading.Lock()
seen = {}
rate = {}

def key_ok(key):
    if not key:
        return False
    digest = hashlib.sha256(key.encode()).hexdigest()
    with lock:
        if not os.path.exists(KEYFILE):
            # Trust on first use: Walter inits right after deploy.
            with open(KEYFILE, "w") as f:
                f.write(digest)
            return True
        with open(KEYFILE) as f:
            return f.read().strip() == digest

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a):
        pass
    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type,X-Queue-Key")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_OPTIONS(self):
        self._json(200, {"ok": True})
    def do_GET(self):
        if self.path == "/game" or self.path.startswith("/game?"):
            try:
                with open(GAMEFILE, "rb") as f: body = f.read()
            except Exception:
                return self._json(404, {"ok": False, "error": "game_missing"})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body); return
        if self.path == "/app" or self.path.startswith("/app?"):
            try:
                with open(APPFILE, "rb") as f: body = f.read()
            except Exception:
                return self._json(404, {"ok": False, "error": "app_missing"})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body); return
        if self.path.startswith("/health"):
            return self._json(200, {"ok": True, "relay": "walter-app"})
        if self.path.startswith("/queue"):
            if not key_ok(self.headers.get("X-Queue-Key", "")):
                return self._json(403, {"ok": False})
            with lock:
                items = []
                if os.path.exists(QUEUE):
                    with open(QUEUE) as f:
                        items = [json.loads(l) for l in f if l.strip()]
                    os.remove(QUEUE)
            return self._json(200, {"ok": True, "items": items})
        return self._proxy()
    def do_POST(self):
        if self.path.startswith("/result-poll"):
            try:
                n = min(int(self.headers.get("Content-Length", "0")), 65536)
                payload = json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                return self._json(400, {"ok": False})
            rid = str(payload.get("request_id") or "")
            init = str(payload.get("initData") or "")
            if not re.fullmatch(r"[A-Za-z0-9_-]{16,80}", rid):
                return self._json(400, {"ok": False})
            try:
                params = dict(urllib.parse.parse_qsl(init))
                uid = int(json.loads(params.get("user") or "{}").get("id") or 0)
            except Exception:
                uid = 0
            meta_path = os.path.join(REQUESTS, rid + ".json")
            result_path = os.path.join(RESULTS, rid + ".json")
            with lock:
                if not os.path.exists(meta_path):
                    return self._json(404, {"ok": False, "status": "unknown"})
                with open(meta_path) as f: meta = json.load(f)
                if uid and meta.get("uid") and int(meta["uid"]) != uid:
                    return self._json(403, {"ok": False})
                if not os.path.exists(result_path):
                    return self._json(200, {"ok": True, "status": "waiting"})
                with open(result_path) as f: result = json.load(f)
            return self._json(200, {"ok": True, "status": "done", "result": result})
        if self.path.startswith("/result"):
            if not key_ok(self.headers.get("X-Queue-Key", "")):
                return self._json(403, {"ok": False})
            try:
                n = min(int(self.headers.get("Content-Length", "0")), 20 * 1024 * 1024)
                payload = json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                return self._json(400, {"ok": False})
            rid = str(payload.get("request_id") or "")
            if not re.fullmatch(r"[A-Za-z0-9_-]{16,80}", rid):
                return self._json(400, {"ok": False})
            data_b64 = str(payload.get("data_b64") or "")
            if len(data_b64) > 16 * 1024 * 1024:
                return self._json(413, {"ok": False})
            if data_b64:
                try: base64.b64decode(data_b64, validate=True)
                except Exception: return self._json(400, {"ok": False})
            result = {
                "text": str(payload.get("text") or "")[:20000],
                "kind": str(payload.get("kind") or "")[:30],
                "filename": os.path.basename(str(payload.get("filename") or "result"))[:120],
                "mime": str(payload.get("mime") or "application/octet-stream")[:100],
                "data_b64": data_b64,
                "ts": time.time(),
            }
            with lock:
                tmp = os.path.join(RESULTS, rid + ".tmp")
                with open(tmp, "w") as f: json.dump(result, f)
                os.replace(tmp, os.path.join(RESULTS, rid + ".json"))
            return self._json(200, {"ok": True})
        if self.path.startswith("/req"):
            try:
                # Edit/describe uploads ride with the request as base64
                # (app compresses images first); cap the whole body.
                n = int(self.headers.get("Content-Length", "0"))
                if n > 9 * 1024 * 1024:
                    return self._json(413, {"ok": False})
                payload = json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                return self._json(400, {"ok": False})
            file_b64 = str(payload.get("file_b64") or "")
            file_mime = str(payload.get("file_mime") or "")[:100]
            file_name = os.path.basename(str(payload.get("file_name") or "upload"))[:120]
            if file_b64:
                if len(file_b64) > 6 * 1024 * 1024:
                    return self._json(413, {"ok": False})
                if not (file_mime.startswith("image/") or file_mime in ("video/webm", "video/mp4")):
                    return self._json(400, {"ok": False})
                try:
                    raw = base64.b64decode(file_b64, validate=True)
                except Exception:
                    return self._json(400, {"ok": False})
                if not raw or len(raw) > 4_500_000:
                    return self._json(413, {"ok": False})
            text = str(payload.get("text") or "").strip()[:3500]
            init = str(payload.get("initData") or "")[:4096]
            nonce = str(payload.get("nonce") or "")[:64]
            if not text or not init or not re.fullmatch(r"[A-Za-z0-9_-]{16,80}", nonce):
                return self._json(400, {"ok": False})
            now = time.time()
            with lock:
                if nonce in seen:
                    return self._json(200, {"ok": True, "dup": True})
                seen[nonce] = now
                for k in [k for k, v in seen.items() if now - v > 3600]:
                    del seen[k]
                ip = self.client_address[0]
                hits = [t for t in rate.get(ip, []) if now - t < 60]
                if len(hits) >= 20:
                    return self._json(429, {"ok": False})
                hits.append(now); rate[ip] = hits
                try:
                    params = dict(urllib.parse.parse_qsl(init))
                    uid = int(json.loads(params.get("user") or "{}").get("id") or 0)
                except Exception:
                    uid = 0
                with open(os.path.join(REQUESTS, nonce + ".json"), "w") as f:
                    json.dump({"uid": uid, "ts": now}, f)
                with open(QUEUE, "a") as f:
                    f.write(json.dumps({"text": text, "initData": init,
                        "needs_file": bool(payload.get("needs_file")) and not file_b64,
                        "file_b64": file_b64, "file_mime": file_mime,
                        "file_name": file_name,
                        "nonce": nonce, "ts": now}) + "\n")
            return self._json(200, {"ok": True, "request_id": nonce})
        return self._proxy()
    def _proxy(self):
        # Plain HTTP/WS proxy to lwproxy (Luanti client).
        try:
            up = socket.create_connection(UPSTREAM, 5)
        except Exception:
            return self._json(502, {"ok": False, "error": "upstream_down"})
        n = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(n) if n else b""
        head = f"{self.command} {self.path} {self.request_version}\r\n"
        for k, v in self.headers.items():
            if k.lower() not in ("host", "content-length"):
                head += f"{k}: {v}\r\n"
        head += f"Host: {UPSTREAM[0]}:{UPSTREAM[1]}\r\nContent-Length: {len(body)}\r\n\r\n"
        up.sendall(head.encode() + body)
        self.connection.settimeout(30); up.settimeout(30)
        def pump(a, b):
            try:
                while True:
                    d = a.recv(65536)
                    if not d: break
                    b.sendall(d)
            except Exception:
                pass
            try: b.shutdown(socket.SHUT_WR)
            except Exception: pass
        t = threading.Thread(target=pump, args=(self.connection, up), daemon=True)
        t.start(); pump(up, self.connection); t.join(2)
        self.close_connection = True

if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
