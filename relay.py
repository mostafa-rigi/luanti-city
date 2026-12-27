#!/usr/bin/env python3
# Walter app request relay (2026-12-27).
# The Mini App POSTs {initData,text,needs_file,nonce} to /req and stays
# open (sendData closed it). Walter polls /queue with a secret key and
# verifies the sender is a Gap member before queueing for the main brain.
# Everything else is proxied to lwproxy so the Luanti city keeps working.
import hashlib, json, os, socket, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", "8080"))
UPSTREAM = ("127.0.0.1", 8081)
DATA = "/data/app-relay"
QUEUE = os.path.join(DATA, "queue.jsonl")
KEYFILE = os.path.join(DATA, "queue-key.sha256")
os.makedirs(DATA, exist_ok=True)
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
        if self.path.startswith("/req"):
            try:
                n = min(int(self.headers.get("Content-Length", "0")), 65536)
                payload = json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                return self._json(400, {"ok": False})
            text = str(payload.get("text") or "").strip()[:3500]
            init = str(payload.get("initData") or "")[:4096]
            nonce = str(payload.get("nonce") or "")[:64]
            if not text or not init or not nonce:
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
                with open(QUEUE, "a") as f:
                    f.write(json.dumps({"text": text, "initData": init,
                        "needs_file": bool(payload.get("needs_file")),
                        "nonce": nonce, "ts": now}) + "\n")
            return self._json(200, {"ok": True})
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
