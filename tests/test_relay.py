"""Test kết nối qua mã CR1- (khác mạng) với ntfy giả lập cục bộ: hub đăng URL, agent chỉ có mã kết nối.

    python tests/test_relay.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    _s.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PORT, NTFY_PORT = 18770, 18771
MSGS: dict[str, list] = {}


class Ntfy(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        MSGS.setdefault(self.path.strip("/"), []).append(body)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def do_GET(self):
        topic = self.path.split("/")[1]
        out = "".join(json.dumps({"event": "message", "message": m}) + "\n" for m in MSGS.get(topic, []))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(out.encode())


def main():
    ok = True

    def check(c, label, d=""):
        nonlocal ok
        print(("PASS " if c else "FAIL ") + label + ("" if c else f"  [{d}]"))
        ok &= bool(c)

    srv = ThreadingHTTPServer(("127.0.0.1", NTFY_PORT), Ntfy)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    os.environ["CLAUDE_REMOTE_NTFY"] = f"http://127.0.0.1:{NTFY_PORT}"
    home = Path(tempfile.mkdtemp(prefix="crrelay-"))
    os.environ["CLAUDE_REMOTE_HOME"] = str(home)
    (home / "hub.json").write_text(json.dumps({"port": PORT, "relay": False}))

    from claude_remote.remote import config, relay
    cfg = config.load()
    code = config.connection_code(cfg)
    p = relay.parse_code(code)
    check(p == {"topic": cfg["topic"], "token": cfg["shared_token"]}, "mã kết nối mã hóa/giải mã")

    # kẻ biết topic nhưng không biết token đăng URL giả -> bị bỏ qua
    relay.publish(cfg["topic"], "token-gia", "ws://evil:1")
    check(relay.resolve(cfg["topic"], cfg["shared_token"]) is None, "URL ký sai bị bỏ qua")
    relay.publish(cfg["topic"], cfg["shared_token"], f"ws://127.0.0.1:{PORT}")
    check(relay.resolve(cfg["topic"], cfg["shared_token"]) == f"ws://127.0.0.1:{PORT}", "resolve URL hợp lệ")
    check(relay._URL_RE.search("INF |  https://abc-def-1.trycloudflare.com  |").group(0)
          == "https://abc-def-1.trycloudflare.com", "đọc URL từ log cloudflared")

    env = dict(os.environ, PYTHONPATH=str(ROOT), CLAUDE_REMOTE_FAKE="1")
    hub = subprocess.Popen([sys.executable, "-m", "claude_remote.remote.main", "hub"], env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.5)
    agent = subprocess.Popen([sys.executable, "-m", "claude_remote.agent.main", "--nogui", "--fake", "--code", code,
                              "--name", "xuong-1", "--config", str(home / "a.json")], env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        out = ""
        for _ in range(40):
            out = subprocess.run([sys.executable, "-m", "claude_remote.remote.main", "targets"], env=env,
                                 capture_output=True, text=True).stdout
            if '"online": true' in out:
                break
            time.sleep(0.5)
        check('"xuong-1"' in out and '"online": true' in out, "agent kết nối chỉ bằng mã CR1-", out)
        r = subprocess.run([sys.executable, "-m", "claude_remote.remote.main", "call", "xuong-1", "ping"], env=env,
                           capture_output=True, text=True)
        check('"pong"' in r.stdout, "gọi method qua hub", r.stdout + r.stderr)
    finally:
        agent.kill()
        hub.kill()
        srv.shutdown()
    print("\nKẾT QUẢ:", "TẤT CẢ PASS" if ok else "CÓ LỖI")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
