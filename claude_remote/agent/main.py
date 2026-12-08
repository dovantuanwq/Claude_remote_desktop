"""claude-agent: chạy trên máy bị điều khiển, chủ động kết nối WebSocket tới hub (vượt NAT, không mở cổng).

Lần đầu chạy claude-agent.exe: cửa sổ hỏi "Mã kết nối" (CR1-..., lấy từ Claude) + tên máy, lưu agent.json cạnh exe.
Khác mạng: mã chứa kênh ntfy bí mật -> agent tự tìm URL wss:// hiện tại của hub (xem remote/relay.py).

Dòng lệnh (không GUI):
    claude-agent --nogui --code CR1-... --name may-mai-kinh
    claude-agent --nogui --hub ws://192.168.1.10:8765 --token <shared_token>     (LAN, cấu hình tay)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import websockets

from claude_remote import __version__
from claude_remote.core import dispatch, system
from claude_remote.core.errors import RemoteError
from claude_remote.remote import relay

BACKOFF = [1, 2, 5, 10, 30]
log = logging.getLogger("agent")

DEFAULTS = {
    "code": None,
    "hub": None,  # URL hub trong LAN (tùy chọn, thử sau URL lấy từ mã kết nối)
    "name": socket.gethostname().lower(),
    "token": None,
    "readonly": False,
    "allow_run_command": True,
    "allow_file_write": False,
}


def base_dir() -> Path:
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else Path.cwd()


def load_config(path: Path, args=None) -> dict:
    cfg = dict(DEFAULTS)
    if path.exists():
        cfg.update(json.loads(path.read_text(encoding="utf-8")))
    for k in ("hub", "name", "token", "code"):
        v = getattr(args, k, None) if args else None
        if v:
            cfg[k] = v
    if args and getattr(args, "readonly", False):
        cfg["readonly"] = True
    return cfg


def save_config(path: Path, cfg: dict):
    keep = {k: cfg.get(k) for k in DEFAULTS if cfg.get(k) is not None}
    path.write_text(json.dumps(keep, indent=2, ensure_ascii=False), encoding="utf-8")


class Agent:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.relay = None
        if cfg.get("code"):
            self.relay = relay.parse_code(cfg["code"])
            cfg["token"] = self.relay["token"]
        # một thread duy nhất: UIA/COM ổn định và lệnh thực hiện tuần tự
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="uia", initializer=dispatch.init_thread)
        self.loop = None
        self.stop = None
        self.ws = None
        self.paused = False
        self.status = "đang khởi động"
        self.online = False
        self.url = None

    # ------------------------------------------------------------ điều khiển từ GUI (thread khác)
    def request_stop(self):
        if self.loop:
            self.loop.call_soon_threadsafe(self.stop.set)
            self._close_ws()

    def set_paused(self, paused: bool):
        self.paused = paused
        if paused:
            dispatch._session_method(False)
            self._close_ws()

    def _close_ws(self):
        ws, loop = self.ws, self.loop
        if ws and loop:
            asyncio.run_coroutine_threadsafe(ws.close(), loop)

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
            if self.paused:
                raise RemoteError("PERMISSION_DENIED", "người dùng đã tạm ngắt agent")
            result = await self.loop.run_in_executor(self.pool, dispatch.call, method, params, self.perms)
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

    def _candidates(self):
        urls = []
        if self.relay:
            try:
                u = relay.resolve(self.relay["topic"], self.relay["token"])
                if u:
                    urls.append(u)
                else:
                    log.info("chưa thấy hub trên kênh relay (máy chính chưa mở Claude?)")
            except Exception as e:
                log.warning("không đọc được kênh relay: %s", e)
        if self.cfg.get("hub"):
            urls.append(self.cfg["hub"])
        return urls

    async def _session(self, url):
        async with websockets.connect(url, ping_interval=20, ping_timeout=60, max_size=64 * 2**20,
                                      open_timeout=15, user_agent_header="claude-agent") as ws:
            await ws.send(json.dumps(self.hello()))
            first = json.loads(await asyncio.wait_for(ws.recv(), 15))
            if first.get("type") == "reject":
                self.status = f"hub từ chối: {first.get('reason')} (sai mã?)"
                raise ConnectionRefusedError(first.get("reason"))
            self.ws, self.online, self.url = ws, True, url
            self.status = "đã kết nối"
            log.info("đã kết nối %s với tên '%s'", url, self.cfg["name"])
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("type") == "req":
                    asyncio.create_task(self.handle(ws, msg))

    async def run(self):
        self.loop = asyncio.get_running_loop()
        self.stop = asyncio.Event()
        attempt = 0
        while not self.stop.is_set():
            if self.paused:
                self.status = "tạm ngắt"
                await asyncio.sleep(0.5)
                continue
            urls = await asyncio.to_thread(self._candidates)
            if not urls:
                self.status = "chưa tìm thấy máy chính (Claude Desktop đã mở chưa?)"
            for url in urls:
                if self.stop.is_set() or self.paused:
                    break
                self.status = "đang kết nối…"
                had_session = False
                try:
                    await self._session(url)
                except (OSError, websockets.WebSocketException, asyncio.TimeoutError, ConnectionRefusedError) as e:
                    log.warning("%s: %s", url, e)
                    if not self.status.startswith("hub từ chối"):
                        self.status = "mất kết nối, đang thử lại"
                finally:
                    had_session = self.ws is not None
                    self.ws, self.online = None, False
                    dispatch._session_method(False)
                if had_session:
                    self.status = "mất kết nối, đang thử lại"
                    attempt = 0
                    break  # vừa có phiên rồi rớt -> tìm lại URL (hub có thể đã đổi URL)
            if self.stop.is_set():
                break
            delay = BACKOFF[min(attempt, len(BACKOFF) - 1)]
            attempt += 1
            try:
                await asyncio.wait_for(self.stop.wait(), delay)
            except asyncio.TimeoutError:
                pass


def _short(p, n=120):
    s = json.dumps(p, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + "…"


def _utf8_console():
    """Console Windows (cp1252/cp437) không in được tiếng Việt."""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def main(argv=None):
    ap = argparse.ArgumentParser(prog="claude-agent")
    ap.add_argument("--code", help="mã kết nối CR1-... (lấy từ Claude: 'cho tôi mã kết nối')")
    ap.add_argument("--hub", help="ws://host:8765 trong LAN (tùy chọn)")
    ap.add_argument("--name", help="tên máy hiển thị trong list_targets")
    ap.add_argument("--token", help="token (chỉ khi không dùng --code)")
    ap.add_argument("--config", help="đường dẫn agent.json")
    ap.add_argument("--readonly", action="store_true", help="chế độ chỉ xem")
    ap.add_argument("--fake", action="store_true", help="desktop giả lập để test")
    ap.add_argument("--nogui", action="store_true", help="không hiện cửa sổ")
    args = ap.parse_args(argv)
    _utf8_console()

    cfg_path = Path(args.config) if args.config else base_dir() / "agent.json"
    cfg = load_config(cfg_path, args)
    handlers = [logging.FileHandler(cfg_path.parent / "agent.log", encoding="utf-8")]
    if sys.stderr is not None:  # exe --noconsole không có stderr
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)
    if args.fake:
        dispatch.use_fake(True)
    elif sys.platform == "win32":
        from claude_remote.core.input import set_dpi_aware
        set_dpi_aware()

    if not args.nogui:
        from .gui import run_gui
        return run_gui(cfg, cfg_path, Agent)
    if not (cfg.get("code") or (cfg.get("hub") and cfg.get("token"))):
        sys.exit("thiếu --code (hoặc --hub và --token)")
    try:
        asyncio.run(Agent(cfg).run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
