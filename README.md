# Claude Remote

Claude điều khiển máy Windows khác qua WebSocket — máy đích không cần Claude Desktop. **Giai đoạn 1 (MVP LAN).**

```
[Claude Desktop] ─MCP stdio─> claude-remote mcp ── hub :8765 <── ws ── claude-agent (máy đích)
```

## Cài đặt (dev, Python 3.10+)
```bat
pip install -r requirements.txt
```

## Chạy
**Máy chính (có Claude Desktop)** – thêm vào `claude_desktop_config.json`:
```json
"mcpServers": {
  "claude-remote": {
    "command": "python",
    "args": ["-m", "claude_remote.remote.main", "mcp"],
    "env": {"PYTHONPATH": "C:\\path\\to\\Claude_remote_desktop"}
  }
}
```
Lấy token cho agent: `python -m claude_remote.remote.main token` (lưu ở `%APPDATA%\claude-remote\hub.json`).
Mở cổng 8765 trên Windows Firewall cho máy chính.

**Máy đích** – tạo `agent.json` trong thư mục chạy:
```json
{"hub": "ws://<IP-máy-chính>:8765", "name": "may-mai-kinh", "token": "<shared_token>",
 "readonly": false, "allow_run_command": true}
```
rồi `python -m claude_remote.agent.main` (log ra `agent.log`).

**CLI dự phòng** (cần hub đang chạy: `claude-remote mcp` hoặc `claude-remote hub`):
```bat
python -m claude_remote.remote.main targets
python -m claude_remote.remote.main call may-mai-kinh ui_tree --json "{\"window\":\"Notepad\"}"
python -m claude_remote.remote.main call may-mai-kinh screenshot --json "{\"scale\":0.5}" --out s.jpg
```

## Test
```bat
python tests\test_local.py          :: Windows: hub + agent cùng máy, mở Notepad thật và gõ chữ
python tests\test_local.py --fake   :: mọi OS: desktop giả lập
```

## Cấu trúc
| Thư mục | Nội dung |
|---|---|
| `claude_remote/core/` | `uia.py` (cây UI gọn, id theo snapshot), `input.py` (SendInput), `capture.py`, `system.py`, `dispatch.py`, `fake.py` |
| `claude_remote/agent/` | client WS, reconnect 1→2→5→10→30s, quyền `readonly`/`allow_run_command` |
| `claude_remote/remote/` | `hub.py` (agent + controller), `mcp_server.py`, `main.py` (mcp/hub/call/targets/token) |
| `skill/` | skill `remote-control` |

MCP tools: `list_targets, start_session, end_session, list_windows, ui_tree, ui_find, ui_act, keys, mouse, screenshot, wait_for, run_command`.

## Chưa làm (giai đoạn sau)
Đóng gói exe/mcpb/skill, ghép nối 6 số (`pair_target` trong skill chưa có), tìm hub qua UDP, tray, wss, diff UI/ảnh, truyền file.
