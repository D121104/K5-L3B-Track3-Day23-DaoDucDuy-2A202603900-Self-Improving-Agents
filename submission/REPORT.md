# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | `mock`, model trong trace là `qwen/qwen3-coder-30b-a3b-instruct`. Không gọi API. |
| Lý do chọn ngưỡng trước val | Chọn tăng ròng ít nhất 4/40 cặp (+10 điểm phần trăm) để không phát hành chỉ vì một vài ca đổi kết quả. Cho phép tối đa 2 hồi quy thường và không chấp nhận hồi quy protected hay lỗi critical. Trần tăng token 20% giữ chi phí trong giới hạn. Báo p và CI 90% để thấy độ bất định, nhưng quyết định theo các ngưỡng thực dụng đã khóa, không bắt buộc p ≤ 0,10. Registry yêu cầu smoke 3/3. |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không. `propose` sinh ứng viên từ `submission/idea.json` và chỉ đổi `system_prompt.md`; không sửa snapshot sau khi sinh. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | 11aed5895457db1704e3411ac386c7f695f26e7cdbd9541cc74a1e2810021a73 |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 7.5 pp |
| Dự đoán Δtoken | 4.0 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 15 / 5 / 5 / 15 |
| Hồi quy protected | 1 |
| Δpass | 0,00 pp |
| McNemar exact p | 1,0000 |
| Khoảng tin cậy 90 % | -12,50 đến 12,50 pp |
| Δtoken | 12,75 % |
| Quyết định | REJECT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | `dev-dedupe-0ca8583033` và `dev-dedupe-8b4a15e2ea` qua visible nhưng trượt `edge_order`. Câu đầu dựa vào yêu cầu giữ lần xuất hiện đầu tiên theo thứ tự gặp, nhận phần tử kiểu list và bỏ sentinel; mã ban đầu dùng `sorted(set(...))`. Câu thứ hai dựa vào yêu cầu đảo thứ tự kết quả: đảo chuỗi phần tử đã giữ, không sắp xếp lại như mã ban đầu. |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | `REJECT`: tăng ròng 0 thấp hơn 4; 5 hồi quy vượt trần 2; 1 hồi quy protected vượt trần 0. Không có lỗi critical và tăng token vẫn dưới trần 20%. Không phát hành v1. |
| Δpass và Δtoken: dự đoán so với đo thật | Δpass dự đoán +7,5 điểm phần trăm, đo được 0: dự đoán cao hơn 7,5 điểm phần trăm. Δtoken dự đoán +4%, đo được +12,75%: thấp hơn số đo 8,75 điểm phần trăm. |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | `merge_config` và `normalize_name` mỗi nhóm có 1 cải thiện và 1 hồi quy; `paginate` và `parse_ts` mỗi nhóm có 1 cải thiện; `round_money` có 1 cải thiện và 3 hồi quy. `val-normalize-name-3840694b19` là ca protected từ đạt thành trượt. Không có ca `dedupe` đổi kết quả, nên lượt đo không ủng hộ giả thuyết cải thiện nhóm đích. |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | 40 cặp chỉ cho bước 2,5 điểm phần trăm mỗi cải thiện ròng. CI 90% từ −12,5 đến +12,5 điểm phần trăm chưa loại được khả năng tăng hoặc giảm thực tế. Nếu xem val nhiều lần rồi chọn ứng viên có điểm cao nhất, điểm val của bản đó sẽ bị thiên lệch. Mode mock cũng không đo hiệu quả của model live. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | CHƯA ĐO. Chưa có cơ sở kết luận kết quả val có lặp lại trên tập held-out hay không. |
| Bước tiếp theo và cách kiểm chứng | Giữ v0 và nguyên trạng khóa, trace, báo cáo của lượt này. Ở vòng mới, kiểm giả thuyết trên dev với các ví dụ có list, sentinel và đảo chiều. Khóa ứng viên và tiêu chí trước khi đo trên tập riêng chưa dùng để chọn bài học. |
