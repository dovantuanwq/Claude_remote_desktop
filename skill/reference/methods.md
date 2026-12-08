# Tham chiếu tool claude-remote

Mọi tool (trừ `list_targets`) có tham số bắt buộc `target` = tên máy trong `list_targets`.

| Tool | Tham số chính | Trả về |
|---|---|---|
| `connection_code` | – | mã `CR1-…` cho claude-agent.exe + trạng thái kết nối khác mạng |
| `list_targets` | – | `tên\|online/offline\|OS\|screens\|user\|last_seen` |
| `start_session` | target | danh sách cửa sổ + ảnh tổng quan (scale 0.25, gray) |
| `end_session` | target | – |
| `list_windows` | target | `hwnd\|title\|class\|x,y,w,h\|flags` |
| `ui_tree` | window (một phần tiêu đề / hwnd / rỗng = foreground), depth=4, max_items=300, filter_roles="Button,Edit", only_visible | `# snapshot` + mỗi dòng `id\|role\|name\|x,y,w,h\|flags[\|v=giá trị]`, thụt lề theo cấp |
| `ui_find` | name (khớp một phần), role, window | như ui_tree, id dạng `f1, f2…`, tìm sâu tới 15 cấp |
| `ui_act` | id, action, value | hành động + thay đổi (cửa sổ mới/đóng, foreground, focus) |
| `keys` | text (Unicode, `\n`=Enter), combo (`ctrl+s`, `alt+f4`, `ctrl+a delete`), repeat | ok |
| `mouse` | action (move/click/double_click/right_click/drag/scroll), x, y, to_x, to_y, amount | ok |
| `screenshot` | region `"x,y,w,h"` hoặc window, scale (0.25–1), gray, quality | ảnh + origin/scale để quy đổi tọa độ |
| `wait_for` | window, name, role, gone, timeout | ok / TIMEOUT (chờ ngay trên máy đích) |
| `run_command` | command (cmd.exe), timeout | exit code + stdout/stderr (giữ 4000 ký tự cuối) |

## ui_act action
`click`, `double_click`, `right_click` (chuột thật vào tâm phần tử) · `invoke` (không cần chuột) · `focus` ·
`set_value` (ValuePattern, fallback ctrl+a + gõ) · `type` (focus rồi gõ thêm) · `toggle` · `select` · `expand` · `collapse` · `scroll_into_view`.

## Quy đổi tọa độ ảnh → màn hình
`x_màn_hình = origin_x + x_ảnh / scale`, `y_màn_hình = origin_y + y_ảnh / scale`.

## Mã lỗi
`TARGET_OFFLINE`, `NOT_PAIRED`, `TIMEOUT`, `DISCONNECTED`, `NOT_FOUND`, `PERMISSION_DENIED`, `BAD_PARAMS`, `ACTION_FAILED`, `UNSUPPORTED`, `HUB_OFFLINE`.
