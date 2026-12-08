---
name: remote-control
description: Điều khiển một máy tính Windows khác qua claude-remote (agent WebSocket). Dùng khi người dùng nói "điều khiển máy …", "vào máy …", "làm trên máy …", nêu tên một máy trong list_targets, hoặc đưa mã ghép nối 6 số.
---

# Điều khiển máy tính từ xa

## Bắt đầu
1. Gọi `list_targets`. Nếu máy người dùng nêu chưa có:
   - Có mã 6 số → `pair_target(code, name)`.
   - Không có → hướng dẫn: chạy claude-agent.exe trên máy đó, đọc mã 6 số ở khay hệ thống.
2. Máy offline → báo người dùng kiểm tra agent và mạng. Không thử lại liên tục.
3. Gọi `start_session(target)` để xem tổng quan rồi mới thao tác.

## Thứ tự ưu tiên (tiết kiệm)
1. `list_windows` → `ui_tree(window, depth nhỏ)` → `ui_act(id)`.
2. Chờ kết quả bằng `wait_for`, không chụp màn hình để kiểm tra.
3. Chỉ dùng `screenshot` khi: ui_tree rỗng hoặc vô nghĩa (app tự vẽ), cần xem đồ họa/biểu đồ, hoặc kiểm tra cuối cùng. Luôn dùng `region` + `scale` + `gray` khi đủ.
4. Không chụp toàn màn hình độ phân giải gốc trừ khi người dùng yêu cầu.

## An toàn
- Máy điều khiển thiết bị (CNC, PLC, máy mài, máy khoan, laser): **không** bấm Start/Run/Home trục, không đổi thông số, không xóa file chương trình nếu người dùng chưa xác nhận rõ ngay trong chat.
- Hỏi trước khi: xóa file, tắt/khởi động lại máy, cài phần mềm, gửi email/tin nhắn, `run_command` có thay đổi hệ thống.
- Không nhập mật khẩu thay người dùng.
- Xong việc → `end_session(target)` và tóm tắt đã làm gì.

## Xử lý lỗi
- `NOT_FOUND`: gọi lại `ui_tree` (giao diện đã đổi) rồi thử lại 1 lần.
- `TIMEOUT` / `DISCONNECTED`: gọi `list_targets` kiểm tra, báo người dùng nếu vẫn offline.
- `PERMISSION_DENIED`: agent đang ở chế độ chỉ xem, báo người dùng.

Chi tiết tham số từng tool: `reference/methods.md`.
