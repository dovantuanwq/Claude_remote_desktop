# Claude Remote

Claude điều khiển máy Windows khác — **cùng hoặc khác mạng**, máy đích không cần cài gì, không cần quyền admin.

```
[Claude Desktop] ─MCP─> claude-remote.exe (hub) ─ cloudflared tunnel ─ Internet ─< claude-agent.exe (máy đích)
                                    └── đăng URL (ký HMAC) lên kênh ntfy bí mật ──┘ agent đọc URL từ đó
```

## Tải về
Trang **Releases → `latest`** của repo (GitHub Actions build tự động trên Windows):

| File | Dùng ở đâu |
|---|---|
| `claude-remote.mcpb` | Máy có Claude Desktop: Settings → Extensions → kéo thả file vào |
| `remote-control.skill` | Máy có Claude Desktop: Settings → Capabilities/Skills → tải lên |
| `claude-agent.exe` | Máy cần điều khiển: chép sang (USB/Zalo/Drive) rồi chạy |
| `claude-remote-standalone.zip` | Thay cho .mcpb nếu muốn tự sửa `claude_desktop_config.json` |

## Cách dùng
1. Cài `claude-remote.mcpb` + `remote-control.skill` vào Claude Desktop, khởi động lại Claude.
2. Hỏi Claude: **"cho tôi mã kết nối"** → nhận mã `CR1-…`.
3. Trên máy cần điều khiển: chạy `claude-agent.exe`, dán mã, đặt tên (vd `may-mai-kinh`), bấm **Kết nối**.
   Chấm xanh = đã kết nối, đỏ = Claude đang điều khiển. **Dừng** / đóng cửa sổ = Claude mất quyền ngay.
4. Nói với Claude: **"vào máy may-mai-kinh, mở Notepad gõ Xin chào"**.

Lần sau chỉ cần mở `claude-agent.exe` (mã lưu trong `agent.json` cạnh exe). Claude Desktop phải đang mở thì agent mới kết nối được.

## Lưu ý
- Kết nối khác mạng dùng Cloudflare quick tunnel (miễn phí, URL đổi mỗi lần mở Claude — agent tự tìm lại qua ntfy.sh).
  Mã `CR1-…` là chìa khóa: ai có mã đều cho máy của họ vào danh sách của bạn được → đừng chia sẻ công khai.
- Antivirus có thể cảnh báo exe chưa ký số / phần mềm điều khiển từ xa: cần IT công ty cho phép.
- App chạy quyền Admin trên máy đích: agent cũng phải chạy Admin mới bấm/gõ được.

## Dev
```bat
pip install -r requirements.txt
python tests\test_local.py [--fake]     :: hub + agent + MCP cùng máy
python tests\test_relay.py              :: kết nối bằng mã CR1- (ntfy giả lập)
powershell -File build\build.ps1        :: build exe/mcpb/skill vào dist\release
```
CLI: `claude-remote.exe code | targets | hub | call <máy> <method> --json "{...}"`.

| Thư mục | Nội dung |
|---|---|
| `claude_remote/core/` | UIA (cây UI gọn), SendInput, chụp màn hình, dispatch, desktop giả lập |
| `claude_remote/agent/` | client WS + reconnect, cửa sổ GUI (mã kết nối, Tạm ngắt, Dừng) |
| `claude_remote/remote/` | hub, MCP server, relay (cloudflared + ntfy), CLI |
| `skill/` | skill `remote-control` |
| `build/`, `.github/workflows/` | PyInstaller, mcpb, CI build Windows |
