# Đưa khoá và bài học mới vào hệ thống

Ba đường đi vào, một cổng ra. Mọi bài đều vào ở trạng thái `needs_review`; người duyệt là
lớp bắt buộc (cùng model giải mù hay bỏ sót), chuẩn nội dung ở
[COURSE_CONTENT_STANDARDS.md](../COURSE_CONTENT_STANDARDS.md).

| Nguồn | Dùng khi | Cách chạy | Kết quả |
|---|---|---|---|
| Danh sách từ có nhãn CEFR | Khoá từ vựng theo chủ đề | Admin → Content Lab: tải CSV/JSON có cột `declared_cefr` (`word`, `part_of_speech`, `topic`, `definition`…), chọn nguồn tham chiếu `oewn`, `cmudict` | Khoá nháp, bài do LLM Groq viết theo mission, đã qua giải mù và `item_rules` |
| Văn bản mở đã ghim | Bài đọc A1–B2 | `scripts/generate_reading_lessons.py --level A2` (in ra); thêm `--write` để lưu | Khoá nháp "Reading from open sources - A2", mỗi bài ghi nguồn + giấy phép trong mô tả |
| Bộ bài tập mở / tệp bài tập | Nhập sẵn câu hỏi | Admin → Khóa học → Nhập dữ liệu ([OPEN_COURSE_IMPORT.md](../OPEN_COURSE_IMPORT.md)) | Khoá nháp, giữ nguồn và giấy phép |

## Bài đọc từ nguồn mở

- Nguồn chỉ là mục trong `backend-service/scripts/reading_passage_manifest.json`: Simple English
  Wikipedia theo `oldid` (CC BY-SA 4.0). Thêm mục mới = kiểm giấy phép và robots.txt, ghim `revision`.
  Không có đường dán URL tự do.
- Mỗi câu phải trích một câu thật trong đoạn; lượt giải mù phải trả lời giống và trích đúng. Dưới 4 câu
  sống sót thì bài bị từ chối. Lời giải hiển thị chính là câu trích đó.
- Prompt chưa được thử với model thật khi viết (không có khoá Groq ở máy dev): lần đầu chạy không có
  `--write`, đọc kết quả, rồi mới ghi. Dùng `--concurrency 2 --delay 6` (mức đã đo trên free tier).

## Duyệt và xuất bản

1. Panel Duyệt & xuất bản của khoá (`CoursePublishDialog`): bấm **Duyệt các bài sạch** để duyệt các bài
   không có cờ cảnh báo. Bài có cờ hoặc sai dạng bị giữ lại, mở từng bài để xác nhận từng câu cờ.
2. Cổng xuất bản kiểm `playable`, `review`, `ai_evidence`, `source_licence`, `level_fit`, `item_quality`.
   Chỉ `level_fit`, `ai_evidence_legacy` và `item_quality` được miễn với lý do từ 20 ký tự.

## Khoá cũ chưa có nhãn

`scripts/backfill_course_labels.py` (mặc định chỉ báo cáo): `Lesson.skill` từ kỹ năng bài tập đo được,
`vocab:<từ>` cho câu hỏi về một từ có trong `vocabulary_items`, và với `--outcomes` một câu "You can …"
do model đề xuất. Không ghi đè, bỏ qua bài đã `approved`, giữ nguyên `review_status`, sao lưu bài vào
`--backup-dir` trước `--write --i-understand`. Chạy từng khoá (`--course`), đọc `--report` CSV trước.
Trên prod: `docker exec lexilingo-backend-service python -m scripts.backfill_course_labels --report /tmp/labels.csv`.
Sau khi ghi, `audit_course_content.py --concept-coverage` để so lại, và `export_course_content.py` để
cập nhật JSON trong repo.

## Chưa có

Danh sách từ có nhãn tự động (bảng `vocabulary_items` toàn `cefr_source=unverified`, nguồn gốc và giấy phép
chưa xác nhận nên không dùng làm nguồn); nhập URL tự do; bài Listening từ nguồn; CEFR-J Grammar Profile
để kiểm cấp ngữ pháp; chạy hàng loạt nhiều job content agent.
