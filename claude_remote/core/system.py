"""Lệnh hệ thống, thông tin máy (đa nền tảng)."""
from __future__ import annotations

import getpass
import locale
import platform
import socket
import subprocess
import sys

from .errors import RemoteError


def screens():
    if sys.platform == "win32":
        try:
            import ctypes
            u = ctypes.windll.user32
            return [[u.GetSystemMetrics(0), u.GetSystemMetrics(1)]]  # màn hình chính
        except Exception:
            pass
    return []


def system_info():
    return {
        "os": f"{platform.system()} {platform.release()}",
        "host": socket.gethostname(),
        "user": getpass.getuser(),
        "screens": screens(),
        "python": platform.python_version(),
    }


def _decode(b: bytes) -> str:
    for enc in ("utf-8", locale.getpreferredencoding(False), "cp1252"):
        try:
            return b.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return b.decode("utf-8", errors="replace")


def run_command(command, timeout=30, max_chars=4000, cwd=None):
    if not command:
        raise RemoteError("BAD_PARAMS", "thiếu command")
    flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
    try:
        p = subprocess.run(command, shell=True, capture_output=True, timeout=float(timeout),
                           cwd=cwd or None, creationflags=flags, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise RemoteError("TIMEOUT", f"lệnh chạy quá {timeout}s")
    out, err = _decode(p.stdout), _decode(p.stderr)
    trunc = len(out) > max_chars or len(err) > max_chars
    # giữ phần cuối - thường chứa kết quả/lỗi quan trọng
    return {"code": p.returncode, "stdout": out[-max_chars:], "stderr": err[-max_chars:], "truncated": trunc}
