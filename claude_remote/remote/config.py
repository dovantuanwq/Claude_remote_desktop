"""Cấu hình hub: hub.json trong CLAUDE_REMOTE_HOME (mặc định %APPDATA%/claude-remote hoặc ~/.claude-remote).

{
  "host": "0.0.0.0", "port": 8765,
  "shared_token": "...",            # agent nào có token này đều vào được (giai đoạn 1: cấu hình tay)
  "agents": {"may-mai-kinh": "..."},# token riêng từng máy (ưu tiên)
  "admin_token": "...",             # cho CLI/MCP khác kết nối vào hub đang chạy
  "relay": true, "topic": "..."     # khác mạng: cloudflared + ntfy (xem relay.py)
}
"""
from __future__ import annotations

import json
import os
import secrets
import sys
from pathlib import Path


def home() -> Path:
    if os.environ.get("CLAUDE_REMOTE_HOME"):
        p = Path(os.environ["CLAUDE_REMOTE_HOME"])
    elif sys.platform == "win32" and os.environ.get("APPDATA"):
        p = Path(os.environ["APPDATA"]) / "claude-remote"
    else:
        p = Path.home() / ".claude-remote"
    p.mkdir(parents=True, exist_ok=True)
    return p


def path() -> Path:
    return home() / "hub.json"


def load() -> dict:
    p = path()
    cfg = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    changed = False
    for k, v in (("host", "0.0.0.0"), ("port", 8765), ("agents", {}), ("known", {}), ("relay", True)):
        if k not in cfg:
            cfg[k], changed = v, True
    for k in ("shared_token", "admin_token", "topic"):
        if not cfg.get(k):
            cfg[k], changed = secrets.token_urlsafe(24), True
    if changed:
        save(cfg)
    return cfg


def save(cfg: dict):
    p = path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def connection_code(cfg: dict) -> str:
    from .relay import make_code
    return make_code(cfg["topic"], cfg["shared_token"])
