"""claude-agent: chạy trên máy bị điều khiển, chủ động kết nối WebSocket tới hub.

    python -m claude_remote.agent.main --hub ws://192.168.1.10:8765 --name may-mai-kinh --token <secret>

Cấu hình đọc từ agent.json cạnh exe (hoặc thư mục hiện tại khi chạy bằng python), tham số dòng lệnh ghi đè.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import websockets

from claude_remote import __version__
from claude_remote.core import dispatch, system
from claude_remote.core.errors import RemoteError

BACKOFF = [1, 2, 5, 10, 30]
log = logging.getLogger("agent")

DEFAULTS = {
    "hub": "ws://127.0.0.1:8765",
    "name": socket.gethostname().lower(),
    "token": None,
    "readonly": False,
    "allow_run_command": True,
    "allow_file_write": False,
}


def base_dir() -> Path:
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else Path.cwd()


def load_config(path: Path, args) -> dict:
    cfg = dict(DEFAULTS)
    if path.exists():
        cfg.update(json.loads(path.read_text(encoding="utf-8")))
    for k in ("hub", "name", "token"):
        v = getattr(args, k, None)
        if v:
            cfg[k] = v
    if getattr(args, "readonly", False):
        cfg["readonly"] = True
    return cfg


class Agent:
    def __init__(self, cfg: dict, cfg_path: Path | None = None):
        self.cfg = cfg
        self.cfg_path = cfg_path
        # một thread duy nhất: UIA/COM ổn định và lệnh thực hiện tuần tự
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="uia", initializer=dispatch.init_thread)
        self.stop = asyncio.Event()
        self.ws = None

    @property
    def perms(self):
        return {k: self.cfg.get(k) for k in ("readonly", "allow_run_command", "allow_file_write")}

    def hello(self):
        info = system.system_info()
        return {"type": "hello", "role": "agent", "name": self.cfg["name"], "token": self.cfg.get("token"),
                "pair_code": None, "version": __version__,
                "info": {"os": info["os"], "screens": info["screens"], "user": info["user"],
                         "readonly": bool(self.cfg.get("readonly"))}}

    async def handle(self, ws, msg):
        rid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        t0 = time.time()
        try:
            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(self.pool, dispatch.call, method, params, self.perms)
            resp = {"type": "res", "id": rid, "ok": True, "result": result}
        except RemoteError as e:
            resp = {"type": "res", "id": rid, "ok": False, "error": e.to_dict()}
        except Exception as e:  # lỗi không lường trước - vẫn trả về, không làm sập agent
            log.exception("method %s lỗi", method)
            resp = {"type": "res", "id": rid, "ok": False, "error": {"code": "INTERNAL", "msg": f"{type(e).__name__}: {e}"}}
        log.info("%s %s -> %s (%.0f ms)", method, _short(params), "ok" if resp["ok"] else resp["error"]["code"],
                 (time.time() - t0) * 1000)
        try:
            await ws.send(json.dumps(resp, ensure_ascii=False))
        except websockets.ConnectionClosed:
            pass

    async def run(self):
        attempt = 0
        while not self.stop.is_set():
            try:
                async with websockets.connect(self.cfg["hub"], ping_interval=20, ping_timeout=60,
                                              max_size=64 * 2**20, open_timeout=10) as ws:
                    await ws.send(json.dumps(self.hello()))
                    first = json.loads(await asyncio.wait_for(ws.recv(), 10))
                    if first.get("type") == "reject":
                        log.error("hub từ chối: %s", first.get("reason"))
                        raise ConnectionRefusedError(first.get("reason"))
                    if first.get("token") and first["token"] != self.cfg.get("token"):
                        self.cfg["token"] = first["token"]
                        self._save_token()
                    log.info("đã kết nối %s với tên '%s'", self.cfg["hub"], self.cfg["name"])
                    attempt = 0
                    self.ws = ws
                    async for raw in ws:
                        msg = json.loads(raw)
                        if msg.get("type") == "req":
                            asyncio.create_task(self.handle(ws, msg))
            except (OSError, websockets.WebSocketException, asyncio.TimeoutError, ConnectionRefusedError) as e:
                log.warning("mất kết nối/không kết nối được: %s", e)
            finally:
                self.ws = None
            if self.stop.is_set():
                break
            delay = BACKOFF[min(attempt, len(BACKOFF) - 1)]
            attempt += 1
            try:
                await asyncio.wait_for(self.stop.wait(), delay)
            except asyncio.TimeoutError:
                pass

    def _save_token(self):
        if not self.cfg_path:
            return
        data = json.loads(self.cfg_path.read_text(encoding="utf-8")) if self.cfg_path.exists() else {}
        data["token"] = self.cfg["token"]
        self.cfg_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _short(p, n=120):
    s = json.dumps(p, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + "…"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="claude-agent")
    ap.add_argument("--hub", help="ws://host:8765 hoặc wss://...")
    ap.add_argument("--name", help="tên máy hiển thị trong list_targets")
    ap.add_argument("--token", help="token do hub cấp (hub.json)")
    ap.add_argument("--config", help="đường dẫn agent.json")
    ap.add_argument("--readonly", action="store_true", help="chế độ chỉ xem")
    ap.add_argument("--fake", action="store_true", help="desktop giả lập để test")
    args = ap.parse_args(argv)

    cfg_path = Path(args.config) if args.config else base_dir() / "agent.json"
    cfg = load_config(cfg_path, args)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(cfg_path.parent / "agent.log", encoding="utf-8")])
    if args.fake:
        dispatch.use_fake(True)
    elif sys.platform == "win32":
        from claude_remote.core.input import set_dpi_aware
        set_dpi_aware()
    try:
        asyncio.run(Agent(cfg, cfg_path).run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
