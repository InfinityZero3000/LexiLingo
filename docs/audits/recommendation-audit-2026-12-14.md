# Kiểm tra gợi ý học tập ngày 14/12/2026

> Cập nhật 15/12/2026. [RecSys v2 và kết quả chạy E2E](recsys-v2-2026-12-15.md) mô tả bản sửa và những điều kiện còn thiếu trước khi mở cho người dùng. Báo cáo dưới đây ghi lại hiện trạng trước khi sửa.

**Kết luận** — Người học B1 chưa được bảo đảm có từ mới trong dải A2–B2. Hệ thống có xếp hạng theo CEFR và mở bài tuần tự nhưng mỗi màn hình đang dùng một cách chọn khác nhau. Đây là báo cáo kiểm tra trên workspace, chưa sửa mã nghiệp vụ.

## Kết quả tái hiện

Các ca dùng dữ liệu giả lập trên PostgreSQL riêng, gọi FastAPI qua ASGI và gọi trực tiếp các hàm chọn ứng viên. RecGraph chạy với điểm tương đồng cố định và cache trong bộ nhớ để tách ảnh hưởng của mô hình. Không truy cập production.

| ID | Tình huống | Quan sát |
|---|---|---|
| R1 | User.level B1, chưa có hồ sơ proficiency | build_profile trả A1. Lexi có dùng user.level dự phòng. |
| R2 | Kho từ có đủ A1–C2, lấy từ mới lần lượt cho cả 6 mức | Mỗi mức chỉ lấy đúng mức đó. B1 nhận avoid và một từ có định nghĩa #N/A. A1 nhận cả I, do, we, where. |
| R3 | 90 từ B1, đã lưu 80 từ đầu, chưa đến hạn | Còn 10 từ mới nhưng lấy được 0 trong lần chạy. Truy vấn không có ORDER BY nên phụ thuộc thứ tự DB. |
| R4 | B1 gọi GET /api/v1/recommendations?surface=vocab&limit=4 khi tắt AI | Không có từ đến hạn thì cả 4 kết quả là khóa học, gồm một C2. Khi 4 từ A1 đến hạn thì chỉ có I, do, we, where. |
| R5 | RecGraph nhận 6 từ và 3 mục khác, surface=vocab, k=4 | Trả 1 từ, 1 khóa, 1 bài và 1 video. Gọi lại chỉ với 6 từ, cùng epoch, vẫn nhận cả 3 mục đã loại qua cache. |
| R6 | Đăng ký 7 khóa, khóa cũ nhất đã hoàn thành | Learner card đưa lại khóa cũ nhất vào suggested_courses. Các khóa thử nghiệm không có bài cũng được chọn. |
| R7 | Bài đầu khóa B1 có một ID tiên quyết chưa hoàn thành | Chi tiết khóa báo khóa bài. Roadmap báo mở, danh sách ứng viên có bài này và start trả HTTP 200. |

27 test backend và 2 test lý do gợi ý AI hiện có đều đạt. Ba probe PostgreSQL và một lượt chạy RecGraph bổ sung cho thấy các khoảng trống trên. Chưa chạy giao diện trên thiết bị, mô hình MiniLM thật hay đo phân phối từ của người dùng thật.

## Nguyên nhân và phạm vi

### Từ vựng

- R1–R3 nằm tại `backend-service/app/services/recommendation_service.py:67–71,106–143,299–345`. Tối đa 40 mục ôn được lấy trước. Từ mới chỉ truy vấn đúng CEFR, giới hạn 80 dòng rồi mới loại ID đã lưu bằng Python. Chưa lọc từ chức năng hoặc định nghĩa rỗng, tạm. Không có nhánh mở rộng C1 theo nhu cầu. Bộ chấm điểm không thể đưa thêm từ ngoài tập ứng viên.
- `backend-service/app/crud/vocabulary.py:553–583,940–1044` loại từ lưu trữ và định nghĩa tạm khỏi hàng ôn. Tuy nhiên bộ 200 từ ban đầu chia theo chủ đề, không theo CEFR. CEFR-J trong repo xếp cả bốn ví dụ vào A1. Không nên loại các từ đó khỏi lịch ôn người học chủ động tạo. Tách từ đơn khỏi cụm như “do research”.
- `backend-service/scripts/seed_vocab_from_anki.py:47–69` ước lượng CEFR theo tần suất. Quick-save mặc định A1 khi thiếu mức và có thể tạo định nghĩa tạm trong kho chung tại `app/crud/vocabulary.py:271–307`. Cần phân biệt nhãn đã kiểm chứng với nhãn mặc định.
- Trong Flutter, Home hiển thị WordOfDayCard tại `flutter-app/lib/features/home/presentation/pages/home_page.dart:212`. Nguồn là `/vocabulary/word-of-day` tại `features/vocabulary/data/datasources/vocabulary_remote_datasource.dart:316`. API và push dùng ngày chia dư tổng số từ, không lọc cấp độ hoặc từ đã biết (`backend-service/app/routes/vocabulary.py:135–169`, `app/tasks/content_prefetch.py:198–245`). Chưa thấy Flutter gọi trực tiếp `/recommendations`.

### Xếp hạng và cache

- R4–R5 nằm tại `backend-service/app/routes/recommendations.py:37–95` và `ai-service/api/services/rec_graph/nodes.py:17,37–66,114–137`. Surface phân biệt cache nhưng không giới hạn loại kết quả. Profile luôn yêu cầu đủ 4 loại. Fallback đẩy từ đến hạn lên trước, các mục còn lại theo thứ tự khóa, bài, từ và video.
- `ai-service/api/services/rec_graph/scoring.py:19–44,114–143` nhân điểm theo độ gần. Với B1, hệ số A1/A2/B1/B2/C1/C2 lần lượt là 0,25 / 0,60 / 0,90 / 1,00 / 0,35 / 0,10. Đây là hệ số, không phải tỷ lệ phân phối. Điểm ôn lấy từ due_concepts, không đọc payload.is_due. Hệ số sequential hiện bằng 0.
- Backend cache 90 giây, AI cache 900 giây. Khóa AI có catalog_version nhưng profile không gửi trường này. Thay đổi tập ứng viên có thể không đổi epoch. Cần kiểm tra lại ID còn đủ điều kiện sau cache. Nếu graph trả HTTP 200 với metadata.error và danh sách rỗng, client vẫn coi hợp lệ và backend có thể cache kết quả rỗng (`graph.py:81–90`, `backend-service/app/services/recommendation_client.py:49–66`).

### Khóa học và lộ trình

- R6 nằm tại `backend-service/app/routes/learner_card.py:82–130`. Lexi xếp khóa gần CEFR trước, chỉ loại 6 đăng ký gần nhất và lấy tối đa 4 gợi ý. Khi thiếu khóa gần mức, C2 vẫn có thể xuất hiện. Chưa dùng mục tiêu hoặc điểm yếu để chọn trong nhóm cùng cấp.
- `backend-service/app/services/recommendation_service.py:188–226,241–297` chỉ lấy khóa đã xuất bản và bỏ khóa có tiến độ 100%. Lấy 80 khóa mới nhất trước khi loại rồi cắt còn 40. Khóa đang học chưa tách khỏi khám phá khóa mới. Bài chỉ lấy trong khóa đã đăng ký, có nội dung và chưa qua, tuân theo thứ tự bài. Level của bài gửi sang AI bằng null. Chưa có chuỗi khóa theo mục tiêu.
- R7 do `backend-service/app/routes/courses.py:254–288` kiểm tra thêm prerequisites. `app/services/lesson_unlock.py:28–60`, roadmap và gợi ý chỉ dựa trên trình tự. Trong 15 file khóa đã xuất bản ở `backend-service/content/courses` không có prerequisites khác rỗng. Số khóa A1/A2/B1/B2/C1/C2 là 4/2/3/4/1/1.
- Flutter Home lấy khóa đang học đầu tiên có tiến độ trên 0 và dưới 100%, API sắp xếp theo hoạt động gần nhất. ContinueLessonLauncher mở nextOpenLesson. Luồng này phù hợp để tiếp tục học. Danh sách khám phá có bộ lọc CEFR thủ công. Lexi chat dùng suggested_courses riêng.

## Tiêu chí đề xuất để sửa và kiểm thử

1. Dùng một nguồn CEFR làm việc, ưu tiên hồ sơ hợp lệ, tiếp đến users.level, cuối cùng A1. Quy tắc chọn nội dung dùng chung cho AI và fallback. Surface vocab chỉ trả từ, tách mục ôn và mục khám phá.
2. Với 10 từ mới B1, thử 2 A2, 6 B1, 2 B2 khi đủ dữ liệu. Ưu tiên đúng chủ đề, kỹ năng yếu, bỏ từ đã biết và lọc theo từ chuẩn hóa trước LIMIT. Chỉ thử một C1 thay thế một B2 khi người học có mục tiêu nâng cao hoặc đã làm tốt B2. Không tự đẩy lên C2 vì thiếu dữ liệu. Đây là tỷ lệ đề xuất, chưa được kiểm chứng bằng dữ liệu học thật.
3. Áp dụng quy tắc lọc cho thẻ Home và push. Giữ đường công khai riêng khi không có phiên. Tránh để dữ liệu người dùng tự lưu chưa duyệt lọt vào gợi ý của người khác.
4. Tách tiếp tục học, khóa mới và ôn tập. Loại toàn bộ đăng ký khỏi nhóm khóa mới bằng truy vấn DB. Kiểm tra khóa có bài khả dụng và dùng chung điều kiện mở bài. Với B1 học tiếng Anh tổng quát, ưu tiên Pre-Intermediate English rồi Upper-Intermediate English. Với mục tiêu IELTS, ưu tiên IELTS Preparation: Target Band 5–6 rồi IELTS Band 6.0–6.5: Breakthrough khi đã sẵn sàng.
5. Kiểm thử lại R1–R7 khi AI hoạt động, mất kết nối và cache còn hiệu lực. Bổ sung tình huống đổi cấp, hủy xuất bản, vừa hoàn thành khóa và đăng nhập tài khoản khác trên cùng thiết bị.
