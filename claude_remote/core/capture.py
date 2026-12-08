"""Chụp màn hình tiết kiệm: region, scale, gray, JPEG chất lượng thấp.

Kết quả luôn kèm `origin` (góc trái trên của vùng, tọa độ màn hình) và `scale` để quy đổi:
    x_màn_hình = origin[0] + x_ảnh / scale
"""
from __future__ import annotations

import base64
import io

from .errors import RemoteError


def parse_region(region):
    if region in (None, "", []):
        return None
    if isinstance(region, str):
        region = [int(float(v)) for v in region.replace(" ", "").split(",")]
    if len(region) != 4:
        raise RemoteError("BAD_PARAMS", "region = [x, y, w, h]")
    x, y, w, h = (int(v) for v in region)
    if w <= 0 or h <= 0:
        raise RemoteError("BAD_PARAMS", "region w, h phải > 0")
    return x, y, w, h


def encode(img, origin=(0, 0), scale=0.5, gray=False, quality=50, fmt="jpeg", max_side=1600):
    ow, oh = img.size
    scale = float(scale or 1)
    if max(ow, oh) * scale > max_side:
        scale = max_side / max(ow, oh)
    if scale != 1:
        img = img.resize((max(1, round(ow * scale)), max(1, round(oh * scale))))
    img = img.convert("L") if gray else img.convert("RGB")
    buf = io.BytesIO()
    fmt = (fmt or "jpeg").lower()
    if fmt == "png":
        img.save(buf, "PNG", optimize=True)
    else:
        fmt = "jpeg"
        img.save(buf, "JPEG", quality=int(quality), optimize=True)
    return {
        "format": fmt, "w": img.size[0], "h": img.size[1], "orig_w": ow, "orig_h": oh,
        "origin": list(origin), "scale": round(scale, 4), "bytes": buf.tell(),
        "data": base64.b64encode(buf.getvalue()).decode(),
    }


def screenshot(region=None, window=None, scale=0.5, gray=False, quality=50, fmt="jpeg"):
    try:
        from PIL import ImageGrab
    except ImportError:
        raise RemoteError("UNSUPPORTED", "thiếu Pillow")
    if window and not region:
        from . import uia
        region = uia.window_rect(window)
    reg = parse_region(region)
    if reg:
        x, y, w, h = reg
        img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
        origin = (x, y)
    else:
        img = ImageGrab.grab(all_screens=True)
        origin = _virtual_origin()
    return encode(img, origin, scale, gray, quality, fmt)


def _virtual_origin():
    try:
        import ctypes
        u = ctypes.windll.user32
        return (u.GetSystemMetrics(76), u.GetSystemMetrics(77))  # SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN
    except Exception:
        return (0, 0)
