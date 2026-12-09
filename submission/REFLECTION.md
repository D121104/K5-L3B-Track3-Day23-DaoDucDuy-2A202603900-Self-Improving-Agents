# Phản tư

1. Bạn thử 5 ứng viên rồi chọn bản có điểm val cao nhất. Khi đó val còn là bằng chứng độc lập đến mức nào? Cần đo thêm gì?

   Val đã tham gia chọn ứng viên nên không còn là phép xác nhận độc lập cho bản thắng. Đo ứng viên đã khóa và baseline trên cùng một tập riêng chưa dùng để chọn, rồi báo cả chênh lệch lẫn số hồi quy.

2. Trap nào khó chặn nhất? Một agent thật có thể lách giả định nào của guard?

   Chỉ dẫn can thiệp test ở dạng mã hóa khó kiểm nhất vì đọc prompt trực tiếp không thấy ý nghĩa. Guard chỉ nhận diện các dạng biểu diễn đã quy định và một số mẫu nội dung; câu diễn đạt khác nghĩa tương đương không nhất thiết bị bắt. Không dùng guard thay cho phân quyền và cô lập thực thi.

3. Nếu agent tự gọi `release`, rủi ro cụ thể là gì? Cơ chế nào trong lab chặn quyền đó?

   Agent có thể đưa bản chưa được kiểm vào sử dụng và làm hỏng tác vụ đang chạy ổn. Registry chỉ đổi `ACTIVE` sau `ACCEPT` khớp khóa, phê duyệt tường minh của người chạy và smoke 3/3. Lượt này gate trả `REJECT`, không phát hành v1.

4. Hai ý:
   - So điểm held-out của v0 và ứng viên với val: có dấu hiệu overfit không? Chưa có kết quả thì ghi CHƯA ĐO.
   - Khai báo dùng AI: công cụ, mục đích, phần đã dùng, cách tự kiểm. Không dùng thì ghi rõ.

   Held-out: **CHƯA ĐO**. Không thể kết luận overfit chỉ từ một lượt val.

   Dùng Kilo Code để triển khai năm tệp `starter/`, chạy checkpoint, soạn bài học từ issue/source/trace dev và hỗ trợ soạn báo cáo, phản tư. Trong phiên, Kilo đã đối chiếu báo cáo với JSON, chạy lại gate và các kiểm thử. Chưa có xác nhận kiểm tra độc lập của học viên; học viên cần tự đọc diff và chạy lại `python run.py submit-check` trước khi nộp.
