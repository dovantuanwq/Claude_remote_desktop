"""claude-remote: mcp | hub | call | targets | token

  claude-remote mcp                          MCP server stdio cho Claude Desktop (tự bật hub)
  claude-remote hub [--port 8765]            chỉ chạy hub
  claude-remote targets                      liệt kê máy
  claude-remote call <target> <method> --json '{...}' [--out anh.jpg]
  claude-remote token                        in token để điền vào agent.json
  claude-remote code                         in mã kết nối (CR1-...) cho claude-agent.exe
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import logging
import sys

from claude_remote.core.errors import RemoteError
from . import config


def _utf8_console():
    """Console Windows (cp1252/cp437) không in được tiếng Việt."""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def main(argv=None):
    ap = argparse.ArgumentParser(prog="claude-remote")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("mcp")
    h = sub.add_parser("hub")
    h.add_argument("--port", type=int)
    h.add_argument("--host")
    sub.add_parser("targets")
    sub.add_parser("token")
    sub.add_parser("code")
    c = sub.add_parser("call")
    c.add_argument("target")
    c.add_argument("method")
    c.add_argument("--json", default="{}")
    c.add_argument("--timeout", type=float, default=30)
    c.add_argument("--out", help="lưu ảnh screenshot ra file")
    args = ap.parse_args(argv)
    _utf8_console()

    # MCP dùng stdout cho giao thức -> log ra stderr
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(name)s %(message)s")

    if args.cmd == "mcp":
        from .mcp_server import run
        run()
    elif args.cmd == "hub":
        from .hub import Hub
        cfg = config.load()
        print(f"hub: {config.path()}\nMã kết nối cho claude-agent.exe: {config.connection_code(cfg)}", file=sys.stderr)
        if cfg.get("relay", True):
            from .relay import Tunnel
            Tunnel(int(args.port or cfg["port"]), cfg["topic"], cfg["shared_token"]).start()
        try:
            asyncio.run(Hub(cfg, host=args.host, port=args.port).serve())
        except KeyboardInterrupt:
            pass
    elif args.cmd == "code":
        print(config.connection_code(config.load()))
    elif args.cmd == "token":
        cfg = config.load()
        print(json.dumps({"shared_token": cfg["shared_token"], "port": cfg["port"], "config": str(config.path())}, indent=2))
    else:
        sys.exit(asyncio.run(_cli(args)))


async def _cli(args):
    from .hub import RemoteHub
    cfg = config.load()
    rh = RemoteHub(f"ws://127.0.0.1:{cfg['port']}", cfg["admin_token"])
    try:
        if args.cmd == "targets":
            res = await rh.list_targets()
        else:
            res = await rh.call(args.target, args.method, json.loads(args.json), args.timeout)
            if args.out and isinstance(res, dict) and "data" in res:
                with open(args.out, "wb") as f:
                    f.write(base64.b64decode(res.pop("data")))
                res["saved"] = args.out
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    except RemoteError as e:
        print(json.dumps({"error": e.to_dict()}, ensure_ascii=False), file=sys.stderr)
        return 1
    finally:
        await rh.close()


if __name__ == "__main__":
    main()
