"""Hub WebSocket: agent kết nối vào; MCP/CLI gửi request tới agent qua hub.

Ba cách dùng:
  Hub              chạy trong event loop hiện tại (`await hub.serve()`)
  ThreadedHub      chạy hub trong thread riêng - dùng trong MCP server
  RemoteHub        kết nối vào một hub đang chạy với vai trò controller (CLI, hoặc MCP khi cổng đã bận)
Cả ba có cùng API async: `call(target, method, params, timeout)` và `list_targets()`.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import secrets
import threading
import time

import websockets

from claude_remote.core.errors import RemoteError
from . import config

log = logging.getLogger("hub")
DEFAULT_TIMEOUT = 30


class _AgentConn:
    def __init__(self, name, ws, info):
        self.name, self.ws, self.info = name, ws, info
        self.pending: dict[str, asyncio.Future] = {}
        self.connected_at = time.time()


class Hub:
    def __init__(self, cfg: dict | None = None, host=None, port=None):
        self.cfg = cfg if cfg is not None else config.load()
        self.host = host or self.cfg.get("host", "0.0.0.0")
        self.port = int(port or self.cfg.get("port", 8765))
        self.agents: dict[str, _AgentConn] = {}
        self._ids = itertools.count(1)
        self.server = None

    # ------------------------------------------------------------ server
    async def start(self):
        self.server = await websockets.serve(self._handler, self.host, self.port, ping_interval=20,
                                             ping_timeout=60, max_size=64 * 2**20)
        log.info("hub lắng nghe ws://%s:%s", self.host, self.port)
        return self

    async def serve(self):
        await self.start()
        await self.server.wait_closed()

    async def close(self):
        if self.server:
            self.server.close()
            await self.server.wait_closed()

    def _check_agent_token(self, name, token):
        if not token:
            return False
        own = self.cfg.get("agents", {}).get(name)
        if own:
            return secrets.compare_digest(own, token)
        shared = self.cfg.get("shared_token")
        return bool(shared) and secrets.compare_digest(shared, token)

    async def _handler(self, ws):
        try:
            hello = json.loads(await asyncio.wait_for(ws.recv(), 10))
        except Exception:
            return
        if hello.get("type") != "hello":
            await ws.send(json.dumps({"type": "reject", "reason": "expected hello"}))
            return
        if hello.get("role") == "controller":
            await self._controller(ws, hello)
        else:
            await self._agent(ws, hello)

    async def _agent(self, ws, hello):
        name = str(hello.get("name") or "").strip().lower()
        if not name:
            await ws.send(json.dumps({"type": "reject", "reason": "missing name"}))
            return
        if not self._check_agent_token(name, hello.get("token")):
            log.warning("từ chối agent '%s' từ %s: bad token", name, ws.remote_address)
            await ws.send(json.dumps({"type": "reject", "reason": "bad token"}))
            return
        old = self.agents.get(name)
        if old:  # cùng tên kết nối lại -> thay kết nối cũ
            self._fail_pending(old, "DISCONNECTED", "agent kết nối lại")
            await old.ws.close()
        conn = _AgentConn(name, ws, hello.get("info") or {})
        conn.info["version"] = hello.get("version")
        self.agents[name] = conn
        self._remember(name, conn.info)
        await ws.send(json.dumps({"type": "welcome", "token": None}))
        log.info("agent '%s' online (%s)", name, ws.remote_address)
        try:
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("type") == "res":
                    fut = conn.pending.pop(str(msg.get("id")), None)
                    if fut and not fut.done():
                        fut.set_result(msg)
                elif msg.get("type") == "event":
                    log.info("event %s: %s %s", name, msg.get("kind"), msg.get("data"))
        except websockets.ConnectionClosed:
            pass
        finally:
            if self.agents.get(name) is conn:
                del self.agents[name]
                self._remember(name, conn.info)
                log.info("agent '%s' offline", name)
            self._fail_pending(conn, "DISCONNECTED", "agent mất kết nối")

    async def _controller(self, ws, hello):
        if not secrets.compare_digest(str(hello.get("token") or ""), self.cfg["admin_token"]):
            await ws.send(json.dumps({"type": "reject", "reason": "bad admin token"}))
            return
        await ws.send(json.dumps({"type": "welcome"}))

        async def one(msg):
            try:
                if msg.get("op") == "list_targets":
                    result = await self.list_targets()
                else:
                    result = await self.call(msg["target"], msg["method"], msg.get("params"), msg.get("timeout"))
                resp = {"type": "res", "id": msg.get("id"), "ok": True, "result": result}
            except RemoteError as e:
                resp = {"type": "res", "id": msg.get("id"), "ok": False, "error": e.to_dict()}
            try:
                await ws.send(json.dumps(resp, ensure_ascii=False))
            except websockets.ConnectionClosed:
                pass

        try:
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("type") == "ctl":
                    asyncio.create_task(one(msg))
        except websockets.ConnectionClosed:
            pass

    # ------------------------------------------------------------ registry
    def _remember(self, name, info):
        known = self.cfg.setdefault("known", {})
        known[name] = {"last_seen": time.strftime("%Y-%m-%d %H:%M:%S"), "info": info}
        try:
            config.save(self.cfg)
        except OSError:
            pass

    @staticmethod
    def _fail_pending(conn, code, msg):
        for fut in conn.pending.values():
            if not fut.done():
                fut.set_result({"ok": False, "error": {"code": code, "msg": msg}})
        conn.pending.clear()

    async def list_targets(self):
        out = []
        names = sorted(set(self.cfg.get("known", {})) | set(self.agents))
        for n in names:
            conn = self.agents.get(n)
            k = self.cfg.get("known", {}).get(n, {})
            info = conn.info if conn else k.get("info", {})
            out.append({"name": n, "online": bool(conn), "os": info.get("os"), "screens": info.get("screens"),
                        "user": info.get("user"), "readonly": info.get("readonly", False),
                        "last_seen": "now" if conn else k.get("last_seen")})
        return out

    async def call(self, target, method, params=None, timeout=None):
        target = str(target or "").strip().lower()
        conn = self.agents.get(target)
        if not conn:
            known = target in self.cfg.get("known", {})
            online = ", ".join(sorted(self.agents)) or "(không có)"
            raise RemoteError("TARGET_OFFLINE" if known else "NOT_PAIRED",
                              f"máy '{target}' {'đang offline' if known else 'chưa ghép nối'}. Máy online: {online}")
        rid = str(next(self._ids))
        fut = asyncio.get_running_loop().create_future()
        conn.pending[rid] = fut
        timeout = float(timeout or DEFAULT_TIMEOUT)
        try:
            await conn.ws.send(json.dumps({"type": "req", "id": rid, "method": method, "params": params or {}},
                                          ensure_ascii=False))
            res = await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise RemoteError("TIMEOUT", f"{method} trên '{target}' quá {timeout:.0f}s")
        except websockets.ConnectionClosed:
            raise RemoteError("DISCONNECTED", f"'{target}' mất kết nối")
        finally:
            conn.pending.pop(rid, None)
        if not res.get("ok"):
            e = res.get("error") or {}
            raise RemoteError(e.get("code", "ERROR"), e.get("msg", ""))
        return res.get("result")


class ThreadedHub:
    """Hub chạy trong thread riêng (event loop riêng); gọi từ loop khác bằng await."""

    def __init__(self, hub: Hub):
        self.hub = hub
        self.loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._err = None
        threading.Thread(target=self._run, daemon=True, name="hub").start()
        self._ready.wait(10)
        if self._err:
            raise self._err

    def _run(self):
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self.hub.start())
        except Exception as e:
            self._err = e
            self._ready.set()
            return
        self._ready.set()
        self.loop.run_forever()

    async def _bridge(self, coro):
        return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coro, self.loop))

    async def call(self, target, method, params=None, timeout=None):
        return await self._bridge(self.hub.call(target, method, params, timeout))

    async def list_targets(self):
        return await self._bridge(self.hub.list_targets())


class RemoteHub:
    """Kết nối tới hub đang chạy (vai trò controller). Tự kết nối lại khi cần."""

    def __init__(self, url, admin_token):
        self.url, self.token = url, admin_token
        self.ws = None
        self.pending: dict[str, asyncio.Future] = {}
        self._ids = itertools.count(1)
        self._lock = asyncio.Lock()

    async def _ensure(self):
        async with self._lock:
            if self.ws is not None:
                return
            try:
                ws = await websockets.connect(self.url, max_size=64 * 2**20, open_timeout=5)
            except OSError as e:
                raise RemoteError("HUB_OFFLINE", f"không kết nối được hub {self.url}: {e}")
            await ws.send(json.dumps({"type": "hello", "role": "controller", "token": self.token}))
            first = json.loads(await ws.recv())
            if first.get("type") != "welcome":
                await ws.close()
                raise RemoteError("PERMISSION_DENIED", f"hub từ chối: {first.get('reason')}")
            self.ws = ws
            asyncio.create_task(self._reader(ws))

    async def _reader(self, ws):
        try:
            async for raw in ws:
                msg = json.loads(raw)
                fut = self.pending.pop(str(msg.get("id")), None)
                if fut and not fut.done():
                    fut.set_result(msg)
        except websockets.ConnectionClosed:
            pass
        finally:
            self.ws = None
            for f in self.pending.values():
                if not f.done():
                    f.set_result({"ok": False, "error": {"code": "HUB_OFFLINE", "msg": "mất kết nối hub"}})
            self.pending.clear()

    async def _req(self, payload, timeout):
        await self._ensure()
        rid = str(next(self._ids))
        fut = asyncio.get_running_loop().create_future()
        self.pending[rid] = fut
        await self.ws.send(json.dumps({"type": "ctl", "id": rid, **payload}, ensure_ascii=False))
        try:
            res = await asyncio.wait_for(fut, timeout + 5)
        except asyncio.TimeoutError:
            raise RemoteError("TIMEOUT", "hub không trả lời")
        finally:
            self.pending.pop(rid, None)
        if not res.get("ok"):
            e = res.get("error") or {}
            raise RemoteError(e.get("code", "ERROR"), e.get("msg", ""))
        return res.get("result")

    async def call(self, target, method, params=None, timeout=None):
        t = float(timeout or DEFAULT_TIMEOUT)
        return await self._req({"op": "call", "target": target, "method": method, "params": params or {}, "timeout": t}, t)

    async def list_targets(self):
        return await self._req({"op": "list_targets"}, 10)

    async def close(self):
        if self.ws:
            await self.ws.close()


def connect_or_start(cfg: dict | None = None, port=None):
    """Dùng cho MCP: tự bật hub (+ tunnel khác mạng) trong thread; nếu cổng đã có hub khác chạy thì làm controller."""
    cfg = cfg if cfg is not None else config.load()
    try:
        th = ThreadedHub(Hub(cfg, port=port))
    except OSError as e:
        log.info("cổng bận (%s) - kết nối vào hub đang chạy", e)
        rh = RemoteHub(f"ws://127.0.0.1:{port or cfg.get('port', 8765)}", cfg["admin_token"])
        rh.tunnel = None
        return rh
    th.tunnel = None
    if cfg.get("relay", True):
        from .relay import Tunnel
        th.tunnel = Tunnel(th.hub.port, cfg["topic"], cfg["shared_token"]).start()
    return th
