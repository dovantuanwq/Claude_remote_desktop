"""Kết nối khác mạng không cần VPS/tên miền/cài đặt trên máy đích.

Máy chính:  cloudflared quick tunnel  ->  https://xxxx.trycloudflare.com  (đổi mỗi lần khởi động)
            URL được ký HMAC bằng token rồi đăng lên kênh ntfy.sh bí mật (topic ngẫu nhiên).
Máy đích:   mã kết nối = {topic, token}. Agent đọc URL mới nhất từ ntfy, kiểm tra chữ ký, kết nối wss://.

Lộ topic thôi không đủ để giả mạo hub (cần token để ký). Token vẫn được hub kiểm tra như LAN.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

log = logging.getLogger("relay")

NTFY = os.environ.get("CLAUDE_REMOTE_NTFY", "https://ntfy.sh")
CODE_PREFIX = "CR1-"
REPUBLISH_EVERY = 3 * 3600  # ntfy.sh giữ tin 12h
_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
_UA = {"User-Agent": "claude-remote"}


# ---------------------------------------------------------------- mã kết nối

def make_code(topic: str, token: str) -> str:
    raw = json.dumps({"t": topic, "k": token}, separators=(",", ":")).encode()
    return CODE_PREFIX + base64.urlsafe_b64encode(raw).decode().rstrip("=")


def parse_code(code: str) -> dict:
    code = (code or "").strip()
    if not code.startswith(CODE_PREFIX):
        raise ValueError("mã kết nối phải bắt đầu bằng CR1-")
    body = code[len(CODE_PREFIX):]
    d = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    return {"topic": d["t"], "token": d["k"]}


def _sign(token: str, url: str) -> str:
    return hmac.new(token.encode(), url.encode(), hashlib.sha256).hexdigest()[:32]


# ---------------------------------------------------------------- ntfy

def publish(topic: str, token: str, ws_url: str, timeout=10):
    body = f"{ws_url}|{int(time.time())}|{_sign(token, ws_url)}".encode()
    req = urllib.request.Request(f"{NTFY}/{topic}", data=body, method="POST", headers=_UA)
    urllib.request.urlopen(req, timeout=timeout).read()


def resolve(topic: str, token: str, timeout=10) -> str | None:
    """URL hub mới nhất có chữ ký hợp lệ, hoặc None."""
    req = urllib.request.Request(f"{NTFY}/{topic}/json?poll=1&since=all", headers=_UA)
    data = urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace")
    best, best_ts = None, -1
    for line in data.splitlines():
        try:
            m = json.loads(line)
            url, ts, sig = m.get("message", "").split("|")
        except (ValueError, AttributeError):
            continue
        if hmac.compare_digest(sig, _sign(token, url)) and int(ts) > best_ts:
            best, best_ts = url, int(ts)
    return best


# ---------------------------------------------------------------- cloudflared

def find_cloudflared() -> str | None:
    exe = "cloudflared.exe" if sys.platform == "win32" else "cloudflared"
    cands = [os.environ.get("CLAUDE_REMOTE_CLOUDFLARED")]
    if getattr(sys, "_MEIPASS", None):  # đóng gói trong exe
        cands.append(str(Path(sys._MEIPASS) / exe))
    if getattr(sys, "frozen", False):
        cands.append(str(Path(sys.executable).parent / exe))
    cands.append(shutil.which("cloudflared"))
    return next((c for c in cands if c and Path(c).exists()), None)


class Tunnel:
    def __init__(self, port: int, topic: str, token: str):
        self.port, self.topic, self.token = port, topic, token
        self.public_url: str | None = None
        self.error: str | None = None
        self.proc = None
        self.last_pub = 0.0

    def start(self):
        threading.Thread(target=self._run, daemon=True, name="tunnel").start()
        threading.Thread(target=self._keeper, daemon=True, name="tunnel-keeper").start()
        return self

    def _keeper(self):
        while True:
            time.sleep(60)
            if self.public_url and time.time() - self.last_pub > REPUBLISH_EVERY:
                self._publish()

    def _run(self):
        while True:
            exe = find_cloudflared()
            if not exe:
                self.error = "không tìm thấy cloudflared - chỉ dùng được trong LAN"
                log.warning(self.error)
                return
            flags = 0x08000000 if sys.platform == "win32" else 0
            self.proc = subprocess.Popen(
                [exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{self.port}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, creationflags=flags)
            for raw in self.proc.stderr:  # cloudflared ghi log ra stderr
                m = _URL_RE.search(raw.decode("utf-8", "replace"))
                if m and not self.public_url:
                    self.public_url = "wss://" + m.group(0)[len("https://"):]
                    log.info("tunnel: %s", self.public_url)
                    self._publish()
            self.public_url = None
            log.warning("cloudflared thoát (code %s) - chạy lại sau 10s", self.proc.wait())
            time.sleep(10)

    def _publish(self):
        for i in range(5):
            try:
                publish(self.topic, self.token, self.public_url)
                self.error = None
                self.last_pub = time.time()
                return
            except Exception as e:
                self.error = f"không đăng được URL lên ntfy: {e}"
                log.warning(self.error)
                time.sleep(2 * (i + 1))
        self.last_pub = time.time() - REPUBLISH_EVERY + 300  # thử lại sau 5 phút

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
