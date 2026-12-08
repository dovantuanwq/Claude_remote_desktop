"""Ánh xạ method -> hàm, kiểm tra quyền. Agent gọi `call()` trong MỘT worker thread duy nhất."""
from __future__ import annotations

import inspect
import os
import sys
import time

from .errors import RemoteError
from . import system

FAKE = os.environ.get("CLAUDE_REMOTE_FAKE") == "1"

# method có thay đổi máy đích -> bị chặn khi readonly
WRITE_METHODS = {"ui_act", "keys", "mouse", "window_action", "set_clipboard", "run_command", "write_file"}

_backend = None
_session = {"active": False, "since": None}


def use_fake(on=True):
    global FAKE, _backend
    FAKE, _backend = on, None


def backend():
    global _backend
    if _backend is None:
        if FAKE:
            from . import fake as b
        elif sys.platform == "win32":
            from . import uia, input as inp, capture

            class b:  # gom về một namespace
                pass
            for n in ("ui_tree", "ui_find", "ui_text", "ui_act", "wait_for", "list_windows",
                      "window_action", "snapshot_state", "init_thread"):
                setattr(b, n, staticmethod(getattr(uia, n)))
            for n in ("keys", "mouse", "get_clipboard", "set_clipboard"):
                setattr(b, n, staticmethod(getattr(inp, n)))
            b.screenshot = staticmethod(capture.screenshot)
            b.run_command = staticmethod(system.run_command)
        else:
            raise RemoteError("UNSUPPORTED", "agent thật chỉ chạy trên Windows (dùng --fake để thử)")
        _backend = b
    return _backend


def init_thread():
    try:
        return backend().init_thread()
    except RemoteError:
        return None


def _session_method(active=True):
    _session["active"] = bool(active)
    _session["since"] = time.time() if active else None
    return {"active": _session["active"]}


def _ping():
    return {"pong": time.time()}


def _get(name):
    simple = {"ping": _ping, "system_info": system.system_info, "session": _session_method}
    if name in simple:
        return simple[name]
    b = backend()
    fn = getattr(b, name, None)
    if fn is None or name.startswith("_") or name == "init_thread":
        raise RemoteError("UNKNOWN_METHOD", f"không có method '{name}'")
    return fn


def call(method: str, params: dict | None, perms: dict | None = None):
    perms = perms or {}
    if perms.get("readonly") and method in WRITE_METHODS:
        raise RemoteError("PERMISSION_DENIED", "agent đang ở chế độ chỉ xem")
    if method == "run_command" and not perms.get("allow_run_command", True):
        raise RemoteError("PERMISSION_DENIED", "agent không cho phép run_command")
    if method == "write_file" and not perms.get("allow_file_write", False):
        raise RemoteError("PERMISSION_DENIED", "agent không cho phép ghi file")
    fn = _get(method)
    params = params or {}
    try:
        inspect.signature(fn).bind(**params)
    except TypeError as e:
        raise RemoteError("BAD_PARAMS", f"{method}: {e}")
    return fn(**params)


def session_active():
    return _session["active"]
