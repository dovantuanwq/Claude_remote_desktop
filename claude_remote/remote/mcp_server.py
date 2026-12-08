"""MCP server (stdio) cho Claude Desktop. Tự bật hub bên trong (hoặc dùng hub đang chạy)."""
from __future__ import annotations

import base64
import logging

try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer as _Server, Image
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server, Image
    from mcp.server.fastmcp.exceptions import ToolError

from claude_remote.core.errors import RemoteError
from . import hub as hubmod

log = logging.getLogger("mcp")

INSTRUCTIONS = """Điều khiển máy Windows khác qua claude-agent. Luôn: list_targets -> start_session(target)
-> list_windows / ui_tree(depth nhỏ) -> ui_act(id). Chỉ screenshot khi cây UI rỗng/vô nghĩa,
dùng region + scale + gray. Xong việc gọi end_session."""

mcp = _Server("claude-remote", instructions=INSTRUCTIONS)
_hub = None


def hub():
    global _hub
    if _hub is None:
        _hub = hubmod.connect_or_start()
    return _hub


async def _call(target, method, params=None, timeout=None):
    try:
        return await hub().call(target, method, {k: v for k, v in (params or {}).items() if v is not None}, timeout)
    except RemoteError as e:
        raise ToolError(f"{e.code}: {e.msg}") from None


def _image(shot):
    return Image(data=base64.b64decode(shot["data"]), format=shot["format"])


def _shot_note(shot):
    return (f"[ảnh {shot['w']}x{shot['h']} ~{shot['bytes'] // 1024}KB; gốc {shot['orig_w']}x{shot['orig_h']}; "
            f"origin={shot['origin']}; scale={shot['scale']} -> x_màn_hình = origin_x + x_ảnh/scale]")


def _changes(r):
    ch = r.get("changes") or {}
    return f"{r.get('done', 'ok')}" + (f"; thay đổi: {ch}" if ch else "; không thấy thay đổi cửa sổ/focus")


@mcp.tool()
async def list_targets() -> str:
    """Danh sách máy đã kết nối/từng kết nối: tên, online/offline, OS, màn hình, lần cuối thấy."""
    try:
        rows = await hub().list_targets()
    except RemoteError as e:
        raise ToolError(f"{e.code}: {e.msg}") from None
    if not rows:
        return "Chưa có máy nào. Gọi connection_code rồi hướng dẫn người dùng chạy claude-agent.exe trên máy đích."
    return "\n".join(
        f"{r['name']}|{'online' if r['online'] else 'offline'}|{r.get('os')}|screens={r.get('screens')}"
        f"|user={r.get('user')}|last_seen={r.get('last_seen')}" + ("|readonly" if r.get("readonly") else "")
        for r in rows)


@mcp.tool()
async def connection_code() -> str:
    """Mã kết nối để đưa cho người dùng nhập vào claude-agent.exe trên máy mới (dùng được cả khác mạng)."""
    from . import config
    cfg = config.load()
    t = getattr(hub(), "tunnel", None)
    if t is None:
        net = "Hub đang chạy ở tiến trình khác; khác mạng phụ thuộc tiến trình đó."
    elif t.public_url:
        net = f"Khác mạng: SẴN SÀNG ({t.public_url})."
    else:
        net = f"Khác mạng: CHƯA sẵn sàng ({t.error or 'đang mở tunnel, thử lại sau vài giây'}). Trong LAN vẫn dùng được."
    return (f"Mã kết nối: {config.connection_code(cfg)}\n{net}\n"
            "Hướng dẫn người dùng: chạy claude-agent.exe trên máy cần điều khiển, dán mã này, đặt tên máy, bấm Kết nối.")


@mcp.tool()
async def start_session(target: str) -> list:
    """Mở phiên điều khiển: trả danh sách cửa sổ + ảnh tổng quan nhỏ (gray, scale thấp). Gọi đầu tiên."""
    await _call(target, "session", {"active": True})
    wins = await _call(target, "list_windows")
    info = await _call(target, "system_info")
    shot = await _call(target, "screenshot", {"scale": 0.25, "gray": True, "quality": 40})
    text = (f"Phiên mở trên '{target}' ({info.get('os')}, user {info.get('user')}, screens {info.get('screens')}).\n"
            f"Cửa sổ ({wins['format']}):\n{wins['windows'] or '(không có)'}\n{_shot_note(shot)}")
    return [text, _image(shot)]


@mcp.tool()
async def end_session(target: str) -> str:
    """Kết thúc phiên điều khiển trên máy đích."""
    await _call(target, "session", {"active": False})
    return f"Đã kết thúc phiên trên '{target}'."


@mcp.tool()
async def list_windows(target: str) -> str:
    """Cửa sổ đang mở: hwnd|title|class|x,y,w,h|flags."""
    r = await _call(target, "list_windows")
    return r["windows"] or "(không có cửa sổ)"


@mcp.tool()
async def ui_tree(target: str, window: str = "", depth: int = 4, only_visible: bool = True,
                  max_items: int = 300, filter_roles: str = "") -> str:
    """Cây UI dạng text gọn của một cửa sổ. window: một phần tiêu đề, hwnd, hoặc rỗng = cửa sổ foreground.
    Mỗi dòng: id|role|name|x,y,w,h|flags[|v=giá trị]. Dùng id cho ui_act. filter_roles: 'Button,Edit'."""
    r = await _call(target, "ui_tree", {"window": window or None, "depth": depth, "only_visible": only_visible,
                                        "max_items": max_items, "filter_roles": filter_roles or None})
    head = f"# {r['snapshot']} '{r['window']}' {r['count']} phần tử" + (" (bị cắt, tăng max_items/giảm depth)" if r["truncated"] else "")
    return f"{head}\n{r['tree']}"


@mcp.tool()
async def ui_find(target: str, name: str = "", role: str = "", window: str = "", max_items: int = 20) -> str:
    """Tìm phần tử theo tên (khớp một phần) và/hoặc role trong cửa sổ, sâu hơn ui_tree. Trả id dùng cho ui_act."""
    r = await _call(target, "ui_find", {"name": name or None, "role": role or None, "window": window or None,
                                        "max_items": max_items})
    return f"# {r['snapshot']} {r['count']} kết quả\n{r['items']}" if r["count"] else "Không tìm thấy."


@mcp.tool()
async def ui_act(target: str, id: str, action: str = "click", value: str = "") -> str:
    """Thao tác phần tử theo id từ ui_tree/ui_find. action: click, double_click, right_click, invoke, focus,
    set_value, type, toggle, select, expand, collapse, scroll_into_view. Kết quả kèm thay đổi (cửa sổ mới, focus)."""
    r = await _call(target, "ui_act", {"id": id, "action": action, "value": value or None})
    return _changes(r)


@mcp.tool()
async def keys(target: str, text: str = "", combo: str = "", repeat: int = 1) -> str:
    """Gõ phím vào cửa sổ đang focus. text: chữ Unicode (\\n = Enter). combo: 'ctrl+s', nhiều tổ hợp cách
    nhau bởi dấu cách ('ctrl+a delete'). combo chạy trước text."""
    await _call(target, "keys", {"text": text or None, "combo": combo or None, "repeat": repeat})
    return "ok"


@mcp.tool()
async def mouse(target: str, action: str = "click", x: int | None = None, y: int | None = None,
                button: str = "left", to_x: int | None = None, to_y: int | None = None, amount: int = 3) -> str:
    """Chuột theo tọa độ màn hình (fallback khi app không có UIA). action: move, click, double_click,
    right_click, drag (to_x,to_y), scroll (amount >0 lên, <0 xuống)."""
    await _call(target, "mouse", {"action": action, "x": x, "y": y, "button": button, "to_x": to_x,
                                  "to_y": to_y, "amount": amount})
    return "ok"


@mcp.tool()
async def screenshot(target: str, region: str = "", window: str = "", scale: float = 0.5, gray: bool = False,
                     quality: int = 50) -> list:
    """Chụp màn hình - TỐN token, chỉ dùng khi ui_tree không đủ. region 'x,y,w,h' (tọa độ màn hình) hoặc
    window (tiêu đề) để chụp một vùng; scale 0.25-1; gray cho chữ/sơ đồ."""
    shot = await _call(target, "screenshot", {"region": region or None, "window": window or None,
                                              "scale": scale, "gray": gray, "quality": quality})
    return [_shot_note(shot), _image(shot)]


@mcp.tool()
async def wait_for(target: str, window: str = "", name: str = "", role: str = "", gone: bool = False,
                   timeout: float = 10) -> str:
    """Chờ ngay trên máy đích (không polling qua mạng) đến khi cửa sổ/phần tử xuất hiện (hoặc biến mất nếu gone)."""
    r = await _call(target, "wait_for", {"window": window or None, "name": name or None, "role": role or None,
                                         "gone": gone, "timeout": timeout}, timeout=timeout + 10)
    return f"ok ({r.get('waited', '?')}s)"


@mcp.tool()
async def run_command(target: str, command: str, timeout: float = 30) -> str:
    """Chạy lệnh shell (cmd) trên máy đích. Hỏi người dùng trước nếu lệnh thay đổi hệ thống."""
    r = await _call(target, "run_command", {"command": command, "timeout": timeout}, timeout=timeout + 10)
    out = f"exit={r['code']}" + (" (output bị cắt, giữ phần cuối)" if r["truncated"] else "")
    if r["stdout"]:
        out += f"\n{r['stdout']}"
    if r["stderr"]:
        out += f"\n[stderr]\n{r['stderr']}"
    return out


def run():
    hub()  # bật hub ngay khi khởi động để agent kết nối được trước lần gọi tool đầu tiên
    mcp.run()
