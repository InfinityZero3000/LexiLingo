# Phân tích hệ thống LexiLingo — 2026-12-25 (bản công khai)

Bản chụp hiện trạng của mã nguồn tại `origin/dev` @ `fbd20ab1`. Phân tích do 7 agent (Opus) thực hiện song song, mỗi agent một miền, nhận định dẫn tới `file:line`. Một số điểm đã được sửa sau ngày chụp; xem bảng trạng thái ở file 02.

| File | Nội dung |
|---|---|
| [01_SRS_KIEM_KE_CHUC_NANG.md](01_SRS_KIEM_KE_CHUC_NANG.md) | SRS hiện trạng: kiểm kê chức năng theo mã, mỗi chức năng có mô tả, actor, mức hoàn thiện, endpoint, file và test |
| [02_VAN_DE_VA_CAI_THIEN.md](02_VAN_DE_VA_CAI_THIEN.md) | Các mục đã đóng sau đợt vá P0 và backlog cải thiện chức năng |
| [04_THUAT_TOAN_CHIEN_LUOC.md](04_THUAT_TOAN_CHIEN_LUOC.md) | Kiểm kê thuật toán (ALG-01…22), so sánh với Duolingo, 12 đề xuất nâng cấp (UPG), chiến lược sản phẩm, nguồn tham khảo |

Bản này đã lược: phân tích production (file 03), các phụ lục, và mọi mục bảo mật, vận hành hoặc pháp lý còn mở.

## Kết luận chính

1. **Độ hoàn thiện cao ở phần lõi.** Học tập, chấm điểm, XP, league và game đạt khoảng 85–90 % (ước lượng của người phân tích). Phần còn mỏng là Social, Premium và Analytics.
2. **Chứng nhận trình độ** đã được siết lại sau đợt vá P0 (#1201, #1215, #1224). Bước tiếp theo là bài thi thích ứng (CAT).
3. **Hướng cạnh tranh:** gia sư AI hiểu lỗi người Việt, kèm tiến bộ được chứng nhận (CAT + IELTS). Về thuật toán, nên làm trước những gì chạy được với dữ liệu nhỏ: Elo/IRT, CAT và chọn bài theo kỳ vọng lợi ích học. FSRS-6 cá nhân hóa và knowledge tracing học sâu để sau, khi đủ dữ liệu.
