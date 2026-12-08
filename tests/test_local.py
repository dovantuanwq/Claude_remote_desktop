"""Test end-to-end trên CÙNG một máy: hub + agent + MCP client (stdio).

  python tests/test_local.py            # Windows: dùng desktop thật (mở Notepad và gõ chữ)
  python tests/test_local.py --fake     # mọi OS: desktop giả lập

Các bước: bật MCP server (tự bật hub) -> bật agent -> list_targets -> start_session -> mở notepad
-> ui_tree -> ui_act click vùng soạn thảo -> keys gõ chữ -> kiểm tra chữ trong cây UI -> screenshot
-> token sai bị từ chối -> agent tự kết nối lại sau khi bị ngắt.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    _s.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PORT = 18765
TEXT = "Xin chào từ Claude Remote 123"


def env(home, fake):
    e = dict(os.environ, CLAUDE_REMOTE_HOME=str(home), PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8")
    if fake:
        e["CLAUDE_REMOTE_FAKE"] = "1"
    return e


def start_agent(home, fake, token, name="test-pc"):
    cmd = [sys.executable, "-m", "claude_remote.agent.main", "--nogui", "--hub", f"ws://127.0.0.1:{PORT}",
           "--name", name, "--token", token, "--config", str(Path(home) / f"{name}.json")]
    if fake:
        cmd.append("--fake")
    return subprocess.Popen(cmd, env=env(home, fake), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def is_err(res):  # mcp 1.x: isError, 2.x: is_error
    return bool(getattr(res, "is_error", getattr(res, "isError", False)))


def text_of(res):
    return "\n".join(c.text for c in res.content if getattr(c, "type", "") == "text")


async def main(fake):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    home = Path(tempfile.mkdtemp(prefix="crtest-"))
    (home / "hub.json").write_text(json.dumps({"port": PORT, "relay": False}))
    from claude_remote.remote import config
    os.environ["CLAUDE_REMOTE_HOME"] = str(home)
    cfg = config.load()

    params = StdioServerParameters(command=sys.executable, args=["-m", "claude_remote.remote.main", "mcp"],
                                   env=env(home, fake))
    agent = bad = None
    ok = True

    def check(cond, label, detail=""):
        nonlocal ok
        print(("PASS " if cond else "FAIL ") + label + (f"  [{detail}]" if detail and not cond else ""))
        ok &= bool(cond)

    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = {t.name for t in (await s.list_tools()).tools}
            check({"list_targets", "start_session", "ui_tree", "ui_act", "keys", "screenshot"} <= tools, "MCP tools", tools)

            agent = start_agent(home, fake, cfg["shared_token"])

            async def wait_online(name="test-pc", want=True, t=15):
                for _ in range(t * 4):
                    out = text_of(await s.call_tool("list_targets", {}))
                    if (f"{name}|online" in out) == want:
                        return out
                    await asyncio.sleep(0.25)
                return out

            out = await wait_online()
            check("test-pc|online" in out, "agent online", out)

            res = await s.call_tool("start_session", {"target": "test-pc"})
            check(not is_err(res) and any(c.type == "image" for c in res.content), "start_session có ảnh", text_of(res))

            res = await s.call_tool("run_command", {"target": "test-pc", "command": "start notepad" if not fake else "notepad"})
            check(not is_err(res), "mở notepad", text_of(res))
            res = await s.call_tool("wait_for", {"target": "test-pc", "window": "Notepad", "timeout": 15})
            check(not is_err(res), "wait_for Notepad", text_of(res))
            await asyncio.sleep(1.0)

            tree = text_of(await s.call_tool("ui_tree", {"target": "test-pc", "window": "Notepad", "depth": 8}))
            print(f"  ui_tree: {len(tree.encode())} bytes")
            m = re.search(r"^\s*(e\d+)\|(Document|Edit)\|", tree, re.M)
            check(m, "tìm thấy vùng soạn thảo", tree[:500])
            if m:
                res = await s.call_tool("ui_act", {"target": "test-pc", "id": m.group(1), "action": "click"})
                check(not is_err(res), "ui_act click", text_of(res))
                res = await s.call_tool("keys", {"target": "test-pc", "text": TEXT})
                check(not is_err(res), "keys gõ chữ", text_of(res))
                await asyncio.sleep(0.5)
                found = text_of(await s.call_tool("ui_find", {"target": "test-pc", "window": "Notepad",
                                                              "role": m.group(2)}))
                check(TEXT in found, "chữ đã xuất hiện trong Notepad", found[:300])

            res = await s.call_tool("screenshot", {"target": "test-pc", "window": "Notepad", "scale": 0.5, "gray": True})
            img = next((c for c in res.content if c.type == "image"), None)
            check(img is not None, "screenshot vùng cửa sổ", text_of(res))
            if img:
                print(f"  screenshot: {len(img.data) * 3 // 4} bytes")

            res = await s.call_tool("ui_tree", {"target": "khong-co"})
            check(is_err(res) and "NOT_PAIRED" in text_of(res), "target lạ -> NOT_PAIRED", text_of(res))

            # token sai
            bad = start_agent(home, fake, "sai-token", name="bad-pc")
            await asyncio.sleep(2)
            out = text_of(await s.call_tool("list_targets", {}))
            check("bad-pc" not in out, "token sai bị từ chối", out)

            # mất kết nối -> agent kết nối lại (giết agent, chạy lại)
            agent.kill()
            agent.wait()
            out = await wait_online(want=False)
            check("test-pc|offline" in out, "agent offline sau khi tắt", out)
            res = await s.call_tool("ui_tree", {"target": "test-pc"})
            check(is_err(res) and "TARGET_OFFLINE" in text_of(res), "gọi máy offline -> TARGET_OFFLINE", text_of(res))
            agent = start_agent(home, fake, cfg["shared_token"])
            out = await wait_online()
            check("test-pc|online" in out, "agent online lại", out)

            if not fake:  # đóng notepad mà không lưu
                await s.call_tool("keys", {"target": "test-pc", "combo": "ctrl+a delete"})
                await s.call_tool("keys", {"target": "test-pc", "combo": "alt+f4"})
            await s.call_tool("end_session", {"target": "test-pc"})

    for p in (agent, bad):
        if p and p.poll() is None:
            p.kill()
    print("\nKẾT QUẢ:", "TẤT CẢ PASS" if ok else "CÓ LỖI")
    return 0 if ok else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--fake", action="store_true", help="desktop giả lập (mặc định khi không phải Windows)")
    a = ap.parse_args()
    sys.exit(asyncio.run(main(a.fake or sys.platform != "win32")))
