"""Cửa sổ nhỏ của claude-agent.exe: nhập mã kết nối, trạng thái, Tạm ngắt / Dừng.

Đóng cửa sổ = Dừng (Claude mất quyền ngay). Chấm màu: xám chưa kết nối, xanh lá đã kết nối, đỏ đang bị điều khiển.
"""
from __future__ import annotations

import asyncio
import socket
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from claude_remote.core import dispatch
from claude_remote.remote import relay

from .main import save_config


def _setup_dialog(root, cfg) -> bool:
    win = tk.Toplevel(root)
    win.title("Claude Remote Agent - Kết nối")
    win.resizable(False, False)
    pad = {"padx": 10, "pady": 4}
    ttk.Label(win, text="Mã kết nối (hỏi Claude trên máy chính: \"cho tôi mã kết nối\"):").grid(row=0, column=0, sticky="w", **pad)
    code = tk.Text(win, width=60, height=3, wrap="char")
    code.grid(row=1, column=0, **pad)
    if cfg.get("code"):
        code.insert("1.0", cfg["code"])
    ttk.Label(win, text="Tên máy (ví dụ: may-mai-kinh):").grid(row=2, column=0, sticky="w", **pad)
    name = ttk.Entry(win, width=40)
    name.insert(0, cfg.get("name") or socket.gethostname().lower())
    name.grid(row=3, column=0, sticky="w", **pad)
    ro = tk.BooleanVar(value=bool(cfg.get("readonly")))
    ttk.Checkbutton(win, text="Chỉ xem (Claude không được bấm/gõ)", variable=ro).grid(row=4, column=0, sticky="w", **pad)
    result = {"ok": False}

    def ok():
        c = code.get("1.0", "end").strip().replace("\n", "").replace(" ", "")
        try:
            relay.parse_code(c)
        except Exception:
            messagebox.showerror("Sai mã", "Mã kết nối không hợp lệ (phải bắt đầu bằng CR1-).", parent=win)
            return
        n = name.get().strip().lower().replace(" ", "-")
        if not n:
            messagebox.showerror("Thiếu tên", "Nhập tên máy.", parent=win)
            return
        cfg.update(code=c, name=n, readonly=ro.get())
        result["ok"] = True
        win.destroy()

    ttk.Button(win, text="Kết nối", command=ok).grid(row=5, column=0, sticky="e", **pad)
    win.protocol("WM_DELETE_WINDOW", win.destroy)
    win.grab_set()
    root.wait_window(win)
    return result["ok"]


def run_gui(cfg, cfg_path, AgentCls):
    root = tk.Tk()
    root.withdraw()
    if not (cfg.get("code") or (cfg.get("hub") and cfg.get("token"))):
        if not _setup_dialog(root, cfg):
            return
        save_config(cfg_path, cfg)

    agent = AgentCls(cfg)
    threading.Thread(target=lambda: asyncio.run(agent.run()), daemon=True, name="agent").start()

    root.deiconify()
    root.title("Claude Remote Agent")
    root.resizable(False, False)
    root.attributes("-topmost", False)
    frm = ttk.Frame(root, padding=10)
    frm.grid()
    dot = tk.Canvas(frm, width=16, height=16, highlightthickness=0)
    dot.grid(row=0, column=0, rowspan=2, padx=(0, 8))
    circle = dot.create_oval(2, 2, 14, 14, fill="gray")
    ttk.Label(frm, text=f"Máy: {cfg['name']}" + ("  (chỉ xem)" if cfg.get("readonly") else ""),
              font=("Segoe UI", 10, "bold")).grid(row=0, column=1, sticky="w")
    status = ttk.Label(frm, text="", width=48)
    status.grid(row=1, column=1, sticky="w")
    btns = ttk.Frame(frm)
    btns.grid(row=2, column=0, columnspan=2, pady=(8, 0), sticky="e")
    pause_btn = ttk.Button(btns, text="Tạm ngắt")
    pause_btn.grid(row=0, column=0, padx=4)

    def toggle_pause():
        agent.set_paused(not agent.paused)
        pause_btn.config(text="Tiếp tục" if agent.paused else "Tạm ngắt")

    def change_code():
        if _setup_dialog(root, cfg):
            save_config(cfg_path, cfg)
            messagebox.showinfo("Đã lưu", "Mở lại claude-agent.exe để dùng mã mới.", parent=root)
            stop()

    def stop():
        agent.request_stop()
        root.after(300, root.destroy)

    pause_btn.config(command=toggle_pause)
    ttk.Button(btns, text="Đổi mã", command=change_code).grid(row=0, column=1, padx=4)
    ttk.Button(btns, text="Dừng", command=stop).grid(row=0, column=2, padx=4)
    root.protocol("WM_DELETE_WINDOW", stop)

    def tick():
        controlled = agent.online and dispatch.session_active()
        color = "red" if controlled else ("green" if agent.online else ("orange" if agent.paused else "gray"))
        dot.itemconfig(circle, fill=color)
        status.config(text="ĐANG BỊ CLAUDE ĐIỀU KHIỂN" if controlled else agent.status)
        root.after(500, tick)

    tick()
    root.mainloop()
