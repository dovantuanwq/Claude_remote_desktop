"""Bàn phím, chuột, clipboard trên Windows (ctypes SendInput, không cần thư viện ngoài).

keys(text="Xin chào")          gõ chữ Unicode (kể cả tiếng Việt), '\\n' = Enter, '\\t' = Tab
keys(combo="ctrl+s")           tổ hợp phím; nhiều tổ hợp cách nhau bằng dấu cách: "ctrl+a delete"
mouse(action="click", x=, y=)  tọa độ màn hình thật (agent bật DPI-aware)
"""
from __future__ import annotations

import ctypes
import time

from .errors import RemoteError

if hasattr(ctypes, "WinDLL"):
    import ctypes.wintypes as wt

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                    ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                    ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]

    class _U(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wt.DWORD), ("u", _U)]

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYUP, UNICODE, EXTENDED = 0x2, 0x4, 0x1

VK = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "return": 0x0D, "shift": 0x10, "ctrl": 0x11,
    "control": 0x11, "alt": 0x12, "pause": 0x13, "capslock": 0x14, "esc": 0x1B, "escape": 0x1B,
    "space": 0x20, "pageup": 0x21, "pgup": 0x21, "pagedown": 0x22, "pgdn": 0x22, "end": 0x23,
    "home": 0x24, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "printscreen": 0x2C,
    "insert": 0x2D, "ins": 0x2D, "delete": 0x2E, "del": 0x2E, "win": 0x5B, "apps": 0x5D,
    "menu": 0x5D, "numlock": 0x90, "scrolllock": 0x91,
    ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF, "`": 0xC0,
    "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
}
VK.update({chr(c).lower(): c for c in range(ord("A"), ord("Z") + 1)})
VK.update({str(d): 0x30 + d for d in range(10)})
VK.update({f"f{i}": 0x6F + i for i in range(1, 25)})
_EXT = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5D}


def _need_win():
    if not hasattr(ctypes, "WinDLL"):
        raise RemoteError("UNSUPPORTED", "chỉ hỗ trợ Windows")


def _send(*inputs):
    arr = (INPUT * len(inputs))(*inputs)
    if user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT)) != len(inputs):
        raise RemoteError("PERMISSION_DENIED",
                          "SendInput bị chặn (cửa sổ đích chạy quyền admin, hoặc màn hình khóa/UAC)")


def _key(vk, up=False):
    flags = (KEYUP if up else 0) | (EXTENDED if vk in _EXT else 0)
    return INPUT(type=INPUT_KEYBOARD, u=_U(ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)))


def _uni(ch, up=False):
    return INPUT(type=INPUT_KEYBOARD,
                 u=_U(ki=KEYBDINPUT(wVk=0, wScan=ord(ch), dwFlags=UNICODE | (KEYUP if up else 0), time=0, dwExtraInfo=0)))


def type_text(text: str, delay=0.0):
    _need_win()
    for ch in text:
        if ch == "\n":
            _send(_key(0x0D), _key(0x0D, True))
        elif ch == "\t":
            _send(_key(0x09), _key(0x09, True))
        elif ch == "\r":
            continue
        else:
            data = ch.encode("utf-16-le")  # ký tự ngoài BMP gồm 2 code unit
            units = [chr(int.from_bytes(data[i:i + 2], "little")) for i in range(0, len(data), 2)]
            _send(*[_uni(u) for u in units], *[_uni(u, True) for u in units])
        if delay:
            time.sleep(delay)


def press_combo(combo: str):
    _need_win()
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    try:
        vks = [VK[p] for p in parts]
    except KeyError as e:
        raise RemoteError("BAD_PARAMS", f"phím không biết: {e.args[0]}. Dùng tên như ctrl, alt, shift, win, enter, f5, a")
    _send(*[_key(v) for v in vks], *[_key(v, True) for v in reversed(vks)])


def keys(text=None, combo=None, repeat=1):
    """combo xử lý trước, rồi đến text. Nhiều combo cách nhau bởi dấu cách."""
    if not text and not combo:
        raise RemoteError("BAD_PARAMS", "cần text hoặc combo")
    for _ in range(max(1, int(repeat))):
        if combo:
            for c in combo.split():
                press_combo(c)
                time.sleep(0.03)
        if text:
            type_text(text)
    return {"ok": True}


# ---------------------------------------------------------------- mouse
_MOVE, _ABS, _VDESK, _WHEEL, _HWHEEL = 0x1, 0x8000, 0x4000, 0x0800, 0x1000
_BTN = {"left": (0x2, 0x4), "right": (0x8, 0x10), "middle": (0x20, 0x40)}


def _mouse(flags, data=0):
    return INPUT(type=INPUT_MOUSE, u=_U(mi=MOUSEINPUT(dx=0, dy=0, mouseData=data, dwFlags=flags, time=0, dwExtraInfo=0)))


def _move(x, y):
    user32.SetCursorPos(int(x), int(y))


def mouse(action="click", x=None, y=None, button="left", clicks=1, to_x=None, to_y=None, amount=3):
    """action: move|click|double_click|right_click|down|up|drag|scroll (amount>0 lên, <0 xuống)."""
    _need_win()
    if x is not None and y is not None:
        _move(x, y)
    down, up = _BTN.get(button, _BTN["left"])
    if action == "move":
        pass
    elif action in ("click", "double_click", "right_click"):
        if action == "right_click":
            down, up = _BTN["right"]
        n = 2 if action == "double_click" else max(1, int(clicks))
        for _ in range(n):
            _send(_mouse(down), _mouse(up))
            time.sleep(0.05)
    elif action == "down":
        _send(_mouse(down))
    elif action == "up":
        _send(_mouse(up))
    elif action == "drag":
        if to_x is None or to_y is None:
            raise RemoteError("BAD_PARAMS", "drag cần to_x, to_y")
        _send(_mouse(down))
        sx, sy = x, y
        for i in range(1, 11):
            _move(sx + (to_x - sx) * i / 10, sy + (to_y - sy) * i / 10)
            time.sleep(0.02)
        _send(_mouse(up))
    elif action == "scroll":
        _send(_mouse(_WHEEL, ctypes.c_uint32(int(amount) * 120).value))
    else:
        raise RemoteError("BAD_PARAMS", "action: move|click|double_click|right_click|down|up|drag|scroll")
    return {"ok": True}


# ---------------------------------------------------------------- clipboard

def get_clipboard():
    _need_win()
    import uiautomation as auto
    return {"text": auto.GetClipboardText()}


def set_clipboard(text):
    _need_win()
    import uiautomation as auto
    auto.SetClipboardText(text or "")
    return {"ok": True}


def set_dpi_aware():
    """Tọa độ UIA, chuột và ảnh chụp cùng hệ pixel vật lý."""
    if not hasattr(ctypes, "WinDLL"):
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
