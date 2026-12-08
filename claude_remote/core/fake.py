"""Desktop giả lập (Notepad) để test hub/agent/MCP trên máy không phải Windows hoặc CI.

Bật bằng biến môi trường CLAUDE_REMOTE_FAKE=1 hoặc `agent --fake`.
`run_command("notepad")` mở một cửa sổ Notepad giả; keys/ui_act thay đổi nội dung thật.
"""
from __future__ import annotations

import itertools
import time

from .errors import RemoteError
from . import capture


class _El:
    def __init__(self, role, name, rect, children=(), value=None, focusable=False):
        self.role, self.name, self.rect = role, name, rect
        self.children, self.value, self.focusable = list(children), value, focusable


class _Desk:
    def __init__(self):
        self.windows = []  # [(hwnd, title, root _El)]
        self.focus = None
        self.hwnd = itertools.count(1001)
        self.snaps = {}
        self.snap_n = itertools.count(1)

    def open_notepad(self):
        doc = _El("Document", "Text editor", (10, 80, 780, 480), value="", focusable=True)
        root = _El("Window", "Untitled - Notepad", (0, 0, 800, 600), [
            _El("MenuBar", "", (0, 30, 800, 24), [
                _El("MenuItem", "File", (5, 30, 40, 24)), _El("MenuItem", "Edit", (50, 30, 40, 24))]),
            doc,
            _El("StatusBar", "", (0, 570, 800, 30), [_El("Text", "Ln 1, Col 1", (10, 575, 100, 20))]),
        ])
        h = next(self.hwnd)
        self.windows.append([h, root.name, root])
        self.focus = doc
        return h

    def find_window(self, window):
        if not self.windows:
            raise RemoteError("NOT_FOUND", f"không thấy cửa sổ '{window}'")
        if window in (None, "", "foreground"):
            return self.windows[-1]
        for w in self.windows:
            if str(window).isdigit() and int(window) == w[0] or str(window).lower() in w[1].lower():
                return w
        raise RemoteError("NOT_FOUND", f"không thấy cửa sổ '{window}'")


D = _Desk()


def _line(eid, e, indent):
    x, y, w, h = e.rect
    flags = "focused" if e is D.focus else ""
    s = f"{' ' * indent}{eid}|{e.role}|{e.name}|{x},{y},{w},{h}|{flags}"
    if e.value:
        s += f"|v={e.value[:120]}"
    return s


def _new_snap():
    sid = f"s{next(D.snap_n)}"
    D.snaps[sid] = {}
    return sid, D.snaps[sid]


def _lookup(eid, snapshot=None):
    for sid in ([snapshot] if snapshot else reversed(list(D.snaps))):
        if eid in D.snaps.get(sid, {}):
            return D.snaps[sid][eid]
    raise RemoteError("NOT_FOUND", f"không có phần tử {eid} - gọi lại ui_tree")


def ui_tree(window=None, depth=4, only_visible=True, max_items=300, filter_roles=None, compact=True):
    hwnd, title, root = D.find_window(window)
    sid, snap = _new_snap()
    lines, n = [], itertools.count(1)

    def walk(e, d, ind):
        if len(lines) >= max_items:
            return
        skip = compact and d > 0 and e.role in ("Pane", "Group") and not e.name
        if not skip:
            eid = f"e{next(n)}"
            snap[eid] = e
            lines.append(_line(eid, e, ind))
            ind += 1
        if d < depth:
            for c in e.children:
                walk(c, d + 1, ind)

    walk(root, 0, 0)
    return {"snapshot": sid, "window": title, "count": len(lines), "truncated": False, "tree": "\n".join(lines)}


def ui_find(name=None, role=None, window=None, automation_id=None, max_items=20):
    _, _, root = D.find_window(window)
    sid, snap = _new_snap()
    out = []

    def walk(e):
        if (not role or e.role.lower() == role.lower()) and (not name or name.lower() in e.name.lower()):
            out.append(e)
        for c in e.children:
            walk(c)
    walk(root)
    lines = []
    for i, e in enumerate(out[:max_items], 1):
        snap[f"f{i}"] = e
        lines.append(_line(f"f{i}", e, 0))
    return {"snapshot": sid, "count": len(lines), "items": "\n".join(lines)}


def ui_text(id=None, window=None, snapshot=None, max_chars=4000):
    e = _lookup(id, snapshot) if id else D.find_window(window)[2]
    return {"text": (e.value or e.name)[:max_chars], "truncated": False}


def ui_act(id, action="click", value=None, snapshot=None):
    e = _lookup(id, snapshot)
    before = D.focus
    if action in ("click", "focus", "double_click") and e.focusable:
        D.focus = e
    elif action == "set_value":
        e.value = value or ""
    elif action == "type":
        D.focus = e
        e.value = (e.value or "") + (value or "")
    ch = {"focus": f"{D.focus.role}|{D.focus.name}"} if D.focus is not before else {}
    return {"done": action, "changes": ch}


def keys(text=None, combo=None, repeat=1):
    if not text and not combo:
        raise RemoteError("BAD_PARAMS", "cần text hoặc combo")
    f = D.focus
    for _ in range(max(1, int(repeat))):
        for c in (combo or "").split():
            if f and c.lower() in ("delete", "backspace") and getattr(f, "_all", False):
                f.value, f._all = "", False
            elif c.lower() == "ctrl+a" and f:
                f._all = True
            elif c.lower() == "enter" and f and f.value is not None:
                f.value += "\n"
        if text and f is not None and f.value is not None:
            f.value += text
    return {"ok": True}


def mouse(action="click", x=None, y=None, **kw):
    return {"ok": True}


def list_windows():
    lines = [f"{h}|{t}|Notepad|0,0,800,600|{'foreground' if i == len(D.windows) - 1 else ''}"
             for i, (h, t, _) in enumerate(D.windows)]
    return {"format": "hwnd|title|class|x,y,w,h|flags", "windows": "\n".join(lines)}


def window_action(window, action):
    w = D.find_window(window)
    if action == "close":
        D.windows.remove(w)
        return {"done": action, "changes": {"closed_windows": [w[1]]}}
    return {"done": action, "changes": {}}


def wait_for(window=None, name=None, role=None, gone=False, timeout=10):
    end = time.time() + float(timeout)
    while True:
        try:
            D.find_window(window)
            found = not (name or role) or bool(ui_find(name=name, role=role, window=window)["count"])
        except RemoteError:
            found = False
        if found != bool(gone):
            return {"ok": True}
        if time.time() > end:
            raise RemoteError("TIMEOUT", f"hết {timeout}s")
        time.sleep(0.1)


def screenshot(region=None, window=None, scale=0.5, gray=False, quality=50, fmt="jpeg"):
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (1280, 720), (0, 90, 160))
    dr = ImageDraw.Draw(img)
    for h, t, root in D.windows:
        dr.rectangle((0, 0, 800, 600), fill="white", outline="black")
        dr.text((10, 8), t, fill="black")
        doc = next((c for c in root.children if c.role == "Document"), None)
        if doc:
            dr.text((14, 84), doc.value or "", fill="black")
    reg = capture.parse_region(region)
    origin = (0, 0)
    if reg:
        x, y, w, h = reg
        img, origin = img.crop((x, y, x + w, y + h)), (x, y)
    return capture.encode(img, origin, scale, gray, quality, fmt)


def get_clipboard():
    return {"text": getattr(D, "clip", "")}


def set_clipboard(text):
    D.clip = text or ""
    return {"ok": True}


def run_command(command, timeout=30, max_chars=4000, cwd=None):
    if "notepad" in str(command).lower():
        h = D.open_notepad()
        return {"code": 0, "stdout": f"(fake) opened notepad hwnd={h}", "stderr": "", "truncated": False}
    from . import system
    return system.run_command(command, timeout, max_chars, cwd)


def snapshot_state():
    return {}


def init_thread():
    return None
