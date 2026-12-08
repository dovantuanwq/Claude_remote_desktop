"""UI Automation (Windows) - cây UI dạng text gọn, id phần tử ổn định trong snapshot.

Dựa trên thư viện `uiautomation`. Mọi hàm phải chạy trên CÙNG một thread đã khởi tạo COM
(agent dùng một worker thread duy nhất, xem core.dispatch.init_thread).

Định dạng một dòng:  e12|Button|Start|120,40,80,24|flags[|v=giá trị]
  - thụt lề 1 dấu cách mỗi cấp
  - flags chỉ ghi điều bất thường: disabled, focused, offscreen
"""
from __future__ import annotations

import itertools
import time
from collections import OrderedDict

import uiautomation as auto

from . import input as inp
from .errors import RemoteError

auto.SetGlobalSearchTimeout(1)

_snap_counter = itertools.count(1)
_snapshots: "OrderedDict[str, dict]" = OrderedDict()  # snap_id -> {eid: control}
_MAX_SNAPSHOTS = 5
_CONTAINERS = {"Pane", "Group", "Custom"}
_VALUE_ROLES = {"Edit", "ComboBox", "Spinner"}


def init_thread():
    """Gọi một lần trong worker thread trước mọi thao tác UIA."""
    init = auto.UIAutomationInitializerInThread(debug=False)
    init.__enter__()
    return init


# ---------------------------------------------------------------- helpers

def _role(c) -> str:
    return (c.ControlTypeName or "").replace("Control", "")


def _clean(s, n=80) -> str:
    s = (s or "").replace("|", "/").replace("\r", " ").replace("\n", " ").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def _rect(c):
    r = c.BoundingRectangle
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def _value(c, role):
    try:
        if role in _VALUE_ROLES:
            p = c.GetValuePattern()
            return p.Value if p else None
        if role == "Document":
            p = c.GetTextPattern()
            return p.DocumentRange.GetText(200) if p else None
    except Exception:
        return None
    return None


def _top_windows():
    root = auto.GetRootControl()
    return [w for w in root.GetChildren() if w.Name or w.ClassName]


def find_window(window=None):
    """window: None/'' = cửa sổ đang foreground; số = hwnd; chuỗi = khớp 1 phần tiêu đề."""
    if window in (None, "", "foreground"):
        c = auto.GetForegroundControl()
        if not c:
            raise RemoteError("NOT_FOUND", "không có cửa sổ foreground")
        return c.GetTopLevelControl() or c
    if isinstance(window, int) or str(window).isdigit():
        c = auto.ControlFromHandle(int(window))
        if not c:
            raise RemoteError("NOT_FOUND", f"không có hwnd {window}")
        return c
    key = str(window).lower()
    wins = _top_windows()
    for w in wins:
        if (w.Name or "").lower() == key:
            return w
    for w in wins:
        if key in (w.Name or "").lower() or key == (w.ClassName or "").lower():
            return w
    raise RemoteError("NOT_FOUND", f"không thấy cửa sổ '{window}'")


def _new_snapshot():
    sid = f"s{next(_snap_counter)}"
    _snapshots[sid] = {}
    while len(_snapshots) > _MAX_SNAPSHOTS:
        _snapshots.popitem(last=False)
    return sid, _snapshots[sid]


def _lookup(eid, snapshot=None):
    if snapshot:
        snap = _snapshots.get(snapshot)
        if snap is None or eid not in snap:
            raise RemoteError("NOT_FOUND", f"{eid} không có trong snapshot {snapshot} (hết hạn?) - gọi lại ui_tree")
        return snap[eid]
    for sid in reversed(_snapshots):
        if eid in _snapshots[sid]:
            return _snapshots[sid][eid]
    raise RemoteError("NOT_FOUND", f"không có phần tử {eid} - gọi lại ui_tree")


def _line(eid, c, indent, only_visible):
    role = _role(c)
    x, y, w, h = _rect(c)
    flags = []
    if not c.IsEnabled:
        flags.append("disabled")
    if c.HasKeyboardFocus:
        flags.append("focused")
    if not only_visible and c.IsOffscreen:
        flags.append("offscreen")
    s = f"{' ' * indent}{eid}|{role}|{_clean(c.Name)}|{x},{y},{w},{h}|{','.join(flags)}"
    v = _value(c, role)
    if v and v != c.Name:
        s += f"|v={_clean(v, 120)}"
    return s


# ---------------------------------------------------------------- methods

def ui_tree(window=None, depth=4, only_visible=True, max_items=300, filter_roles=None, compact=True):
    win = find_window(window)
    sid, snap = _new_snapshot()
    roles = {r.strip() for r in filter_roles.split(",")} if isinstance(filter_roles, str) and filter_roles else set(filter_roles or [])
    lines, counter, truncated = [], itertools.count(1), False

    def walk(c, d, indent):
        nonlocal truncated
        if truncated:
            return
        if len(lines) >= max_items:
            truncated = True
            return
        try:
            role = _role(c)
            if only_visible and d > 0:
                x, y, w, h = _rect(c)
                if c.IsOffscreen or w <= 0 or h <= 0:
                    return
            skip = (compact and d > 0 and role in _CONTAINERS and not c.Name) or (roles and role not in roles)
            if not skip:
                eid = f"e{next(counter)}"
                snap[eid] = c
                lines.append(_line(eid, c, indent, only_visible))
                indent += 1
            if d < depth:
                for ch in c.GetChildren():
                    walk(ch, d + 1, indent)
        except Exception:  # phần tử biến mất giữa chừng
            return

    walk(win, 0, 0)
    return {"snapshot": sid, "window": _clean(win.Name), "count": len(lines),
            "truncated": truncated, "tree": "\n".join(lines)}


def _match(c, name, role, automation_id):
    if role and _role(c).lower() != role.lower():
        return False
    if automation_id and c.AutomationId != automation_id:
        return False
    if name and name.lower() not in (c.Name or "").lower():
        return False
    return True


def _search(win, name=None, role=None, automation_id=None, max_depth=15, limit=20):
    out = []

    def walk(c, d):
        if len(out) >= limit:
            return
        try:
            if d > 0 and _match(c, name, role, automation_id):
                out.append(c)
            if d < max_depth:
                for ch in c.GetChildren():
                    walk(ch, d + 1)
        except Exception:
            return

    walk(win, 0)
    return out


def ui_find(name=None, role=None, window=None, automation_id=None, max_items=20):
    if not (name or role or automation_id):
        raise RemoteError("BAD_PARAMS", "cần name, role hoặc automation_id")
    win = find_window(window)
    sid, snap = _new_snapshot()
    lines = []
    for i, c in enumerate(_search(win, name, role, automation_id, limit=max_items), 1):
        eid = f"f{i}"
        snap[eid] = c
        lines.append(_line(eid, c, 0, False))
    return {"snapshot": sid, "count": len(lines), "items": "\n".join(lines)}


def ui_text(id=None, window=None, snapshot=None, max_chars=4000):
    c = _lookup(id, snapshot) if id else find_window(window)
    texts = []
    try:
        p = c.GetTextPattern()
        if p:
            texts.append(p.DocumentRange.GetText(max_chars))
    except Exception:
        pass
    if not texts:
        def walk(x, d):
            if sum(len(t) for t in texts) > max_chars or d > 12:
                return
            if x.Name:
                texts.append(x.Name)
            v = _value(x, _role(x))
            if v:
                texts.append(v)
            for ch in x.GetChildren():
                walk(ch, d + 1)
        walk(c, 0)
    text = "\n".join(texts)
    return {"text": text[:max_chars], "truncated": len(text) > max_chars}


def _state():
    try:
        fg = auto.GetForegroundControl()
        fg = fg.GetTopLevelControl() or fg if fg else None
        foc = auto.GetFocusedControl()
        wins = {w.NativeWindowHandle: w.Name for w in _top_windows() if w.Name}
        return {
            "fg": (fg.NativeWindowHandle, fg.Name) if fg else None,
            "focus": f"{_role(foc)}|{_clean(foc.Name, 40)}" if foc else None,
            "wins": wins,
        }
    except Exception:
        return {"fg": None, "focus": None, "wins": {}}


def changes(before, after):
    ch = {}
    new = [t for h, t in after["wins"].items() if h not in before["wins"]]
    gone = [t for h, t in before["wins"].items() if h not in after["wins"]]
    if new:
        ch["new_windows"] = new
    if gone:
        ch["closed_windows"] = gone
    if after["fg"] != before["fg"] and after["fg"]:
        ch["foreground"] = after["fg"][1]
    if after["focus"] != before["focus"]:
        ch["focus"] = after["focus"]
    return ch


def snapshot_state():
    return _state()


ACTIONS = ("click", "double_click", "right_click", "invoke", "focus", "set_value", "type",
           "toggle", "select", "expand", "collapse", "scroll_into_view")


def ui_act(id, action="click", value=None, snapshot=None):
    if action not in ACTIONS:
        raise RemoteError("BAD_PARAMS", f"action phải là một trong {ACTIONS}")
    c = _lookup(id, snapshot)
    before = _state()
    try:
        if action == "click":
            c.Click(simulateMove=False, waitTime=0)
        elif action == "double_click":
            c.DoubleClick(simulateMove=False, waitTime=0)
        elif action == "right_click":
            c.RightClick(simulateMove=False, waitTime=0)
        elif action == "invoke":
            p = c.GetInvokePattern()
            if not p:
                raise RemoteError("UNSUPPORTED", "phần tử không hỗ trợ Invoke - dùng click")
            p.Invoke()
        elif action == "focus":
            c.SetFocus()
        elif action == "set_value":
            p = c.GetValuePattern()
            if p and not p.IsReadOnly:
                p.SetValue(value or "")
            else:
                c.SetFocus()
                inp.keys(combo="ctrl+a")
                inp.keys(text=value or "")
        elif action == "type":
            c.SetFocus()
            inp.keys(text=value or "")
        elif action == "toggle":
            c.GetTogglePattern().Toggle()
        elif action == "select":
            c.GetSelectionItemPattern().Select()
        elif action == "expand":
            c.GetExpandCollapsePattern().Expand()
        elif action == "collapse":
            c.GetExpandCollapsePattern().Collapse()
        elif action == "scroll_into_view":
            c.GetScrollItemPattern().ScrollIntoView()
    except RemoteError:
        raise
    except Exception as e:
        raise RemoteError("ACTION_FAILED", f"{action} trên {id}: {e}")
    time.sleep(0.2)
    return {"done": action, "changes": changes(before, _state())}


def wait_for(window=None, name=None, role=None, gone=False, timeout=10):
    """Chờ ngay trên agent: cửa sổ (chỉ window) hoặc phần tử (name/role) xuất hiện/biến mất."""
    end = time.time() + float(timeout)
    while True:
        try:
            if name or role:
                found = bool(_search(find_window(window), name, role, limit=1))
            else:
                find_window(window)
                found = True
        except RemoteError:
            found = False
        if found != bool(gone):
            return {"ok": True, "waited": round(timeout - (end - time.time()), 2)}
        if time.time() >= end:
            raise RemoteError("TIMEOUT", f"hết {timeout}s chờ {'mất' if gone else 'thấy'} {name or role or window}")
        time.sleep(0.3)


def list_windows():
    fg = auto.GetForegroundControl()
    fg_h = (fg.GetTopLevelControl() or fg).NativeWindowHandle if fg else 0
    lines = []
    for w in _top_windows():
        try:
            if not w.Name or w.IsOffscreen and not _is_minimized(w):
                continue
            x, y, ww, hh = _rect(w)
            flags = []
            if w.NativeWindowHandle == fg_h:
                flags.append("foreground")
            if _is_minimized(w):
                flags.append("minimized")
            lines.append(f"{w.NativeWindowHandle}|{_clean(w.Name)}|{w.ClassName}|{x},{y},{ww},{hh}|{','.join(flags)}")
        except Exception:
            continue
    return {"format": "hwnd|title|class|x,y,w,h|flags", "windows": "\n".join(lines)}


def _is_minimized(w):
    try:
        p = w.GetWindowPattern()
        return bool(p) and p.WindowVisualState == auto.WindowVisualState.Minimized
    except Exception:
        return False


def window_action(window, action):
    w = find_window(window)
    before = _state()
    if action == "focus":
        if _is_minimized(w):
            w.ShowWindow(auto.SW.Restore)
        w.SetActive()
        w.SetTopmost(False)
    elif action == "minimize":
        w.ShowWindow(auto.SW.Minimize)
    elif action == "maximize":
        w.ShowWindow(auto.SW.Maximize)
    elif action == "restore":
        w.ShowWindow(auto.SW.Restore)
    elif action == "close":
        p = w.GetWindowPattern()
        p.Close() if p else w.SendKeys("{Alt}{F4}")
    else:
        raise RemoteError("BAD_PARAMS", "action: focus|minimize|maximize|restore|close")
    time.sleep(0.2)
    return {"done": action, "changes": changes(before, _state())}


def window_rect(window):
    return _rect(find_window(window))
