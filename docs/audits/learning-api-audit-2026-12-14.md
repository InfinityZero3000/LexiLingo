# Kiểm tra 10 nhóm API học tập — 2026-12-14

## Kết quả sau sửa

Đã sửa trực tiếp trên nhánh hiện tại:

- Từ chối câu hỏi không thuộc bài; demo chỉ dùng cho bài rỗng ở môi trường không phải production.
- Lấy loại chấm, loại ghi nhận năng lực và loại lưu trong QuestionAttempt từ nội dung server; client không thể đổi cách chấm.
- Khóa user → attempt theo cùng thứ tự với completion, chống gửi đáp án trùng và đáp án chạy đồng thời với completion. Retry đáp án sai cuối cùng vẫn trả kết quả đã ghi.
- Tiến độ ôn tính theo số từ đã ôn khác nhau trong ngày UTC, độc lập giới hạn tải và số từ đang chờ; tối đa 100%.
- Gợi ý dự phòng ưu tiên từ đến hạn, giữ thứ tự ngày ôn và dùng chung bộ lọc của hàng đợi ôn từ.
- Sửa bảng xếp hạng không tăng số bài hoàn thành; hỗ trợ lượt học 0 XP và giữ đúng hạng người dùng khi tạo entry mới.
- Sửa PostgreSQL CASE ép lịch ôn UTC sang timestamptz, gây lệch +7 giờ khi lưu lại từ trên máy chủ múi giờ Việt Nam.

Kiểm thử cuối: **642 passed** trên PostgreSQL 16 riêng, database UTF-8 `lexilingo_api_fixes_test`, cổng 55439. Bao gồm **22 ca hồi quy mới**, hai yêu cầu đồng thời trên các kết nối độc lập, lịch ôn trong session `Asia/Ho_Chi_Minh`, và luồng HTTP đăng ký khóa → bắt đầu bài → trả lời → hoàn thành → XP/tiến độ/streak/huy hiệu/leaderboard → retry. Các ca API chạy qua ASGI của ứng dụng với DB thật.

Ba file test mới đạt ruff; sáu file nghiệp vụ sửa không phát sinh chẩn đoán ruff mới so với HEAD; diff whitespace hợp lệ. Code reviewer và security reviewer không còn phát hiện chặn sau các bản sửa. Không thêm migration vì writer QuestionAttempt duy nhất đã dùng khóa giao dịch chung, được xác minh bằng test đồng thời.

Các test liên quan đã chạy gồm học bài, ôn/lưu từ, gợi ý, tiến độ, streak, nhiệm vụ, huy hiệu, leaderboard, placement, publish gate, XP và gamification. Lượt cuối: `642 passed, 563 warnings in 77.43s`; cảnh báo chủ yếu là deprecation có sẵn. Log: `/private/tmp/lexilingo-api-fixes-verified.log`.

PostgreSQL được khởi tạo trong `/private/tmp` và dừng sau kiểm tra. Dùng cấu hình test tách biệt để không nạp `.env` local đang lỗi parse; không sửa cấu hình dự án chỉ để chạy test.

Phần kiểm thử này chưa bao gồm E2E giao diện Flutter trên trình duyệt/thiết bị, nối giao diện mới cho `/recommendations`, hoặc sửa dữ liệu lịch sử trên production. Các nội dung kiểm tra ban đầu dưới đây được giữ lại làm đối chiếu; trạng thái lỗi đã được thay thế bởi kết quả sau sửa ở mục này.

## Kiểm tra ban đầu

Phạm vi: mã nguồn hiện tại trong workspace, bao gồm thay đổi chưa commit. Kiểm tra API, đường gọi Flutter/admin, test có sẵn và một số logic trọng yếu. Không sửa mã nghiệp vụ, không gọi production. Đây không phải chứng nhận toàn bộ logic đã đúng.

## Kết luận

- 10/10 nhóm có API backend tương ứng, đã được đăng ký trong `backend-service/app/main.py`.
- Lộ trình cố định và chọn khóa theo trình độ đã có đường gọi Flutter. Không tìm thấy Flutter gọi `/recommendations` sau khi tìm trong toàn bộ `flutter-app/lib`.
- Chưa tìm thấy E2E giao diện → backend → DB bao phủ 10 nhóm này. `flutter-app/integration_test` chỉ có thử nghiệm âm thanh. CI chạy `flutter test`, chưa thấy job chạy E2E các hành trình học này.
- Một số test kiểm tra API với DB thật đã có, đặc biệt learning/achievement/publish gate/placement. Nhiều test route khác dùng mock DB; không thể xem tất cả là E2E.

## Đối chiếu chức năng

Tất cả đường dẫn dưới đây có tiền tố `/api/v1`.

| Nhóm | API hiện có tiêu biểu | Tích hợp và mức hoàn thiện qua mã nguồn |
|---|---|---|
| Ôn từ thông minh | `GET /vocabulary/due`, `POST /vocabulary/review/{id}` | Flutter flashcard/quiz đã gọi; có lịch FSRS và chống trả XP nhiều lần/ngày; tiến độ trả về sai ý nghĩa |
| Chấm bài tập | `POST /learning/attempts/{id}/answer`, `POST /learning/attempts/{id}/complete` | Flutter đã nối; có ghi kết quả, trừ tim, tính điểm và thưởng; còn lỗi câu hỏi không tồn tại và rủi ro đồng thời |
| Theo dõi tiến độ | `GET /progress/me`, `/progress/weekly`, `/progress/courses/{id}` | Flutter đã nối; có thống kê và cache; DB integration chưa chạy được trong lượt này |
| Streak, nhiệm vụ | `GET /progress/streak`, `GET /challenges/daily`, các endpoint claim | Flutter đã nối; có test ngày UTC, cache, claim và streak; chưa xác nhận trọn luồng bằng DB local |
| Huy hiệu | `GET /gamification/achievements`, `/achievements/me`, `POST /achievements/check` | Flutter đã nối; có test API+DB từ hoàn thành bài đến mở khóa, cùng test ẩn huy hiệu và chống mở trùng |
| Lộ trình cá nhân | `GET /learning/courses/{id}/roadmap`, `POST /users/me/start-learning`, `GET /recommendations` | Roadmap/start-learning đã nối Flutter; API gợi ý có profile/mastery nhưng chưa tìm thấy client Flutter gọi, fallback có lỗi thứ tự |
| Sổ từ vựng | `GET/POST /vocabulary/collection`, `POST /collection/quick-save`, `/vocabulary/decks` | Flutter đã nối; có lưu nhanh, deck, test phân tách người dùng; chưa khẳng định đã đủ mọi thao tác của một sổ từ hoàn chỉnh |
| Bảng xếp hạng | `GET /gamification/leaderboard`, `/leaderboard/me` | Flutter đã nối; có test xếp hạng và hòa điểm; chưa thấy đủ tuần/tháng/nhóm bạn như danh sách ý tưởng ban đầu |
| Kiểm tra trình độ | `GET /proficiency/placement-test`, `POST /placement-test/submit` | Flutter đã nối; có chống trùng ID, thiếu câu, hiệu chỉnh đoán mò, tách working/certified level; chưa xác nhận DB integration trong lượt này |
| Quản lý nội dung | `/admin/courses`, `/admin/units`, `/admin/lessons`, `/admin/questions`, `/admin/vocabulary` | Admin đã nối; có CRUD, review, publish gate và kiểm tra dữ liệu đầu vào; E2E admin đến ứng dụng người học chưa thấy |

## Phát hiện

### P1 — Câu hỏi không tồn tại, đáp án rỗng vẫn được chấm đúng

- `backend-service/app/routes/learning.py:894` tìm câu hỏi trong nội dung bài.
- Nếu không tìm thấy, dòng 949–952 so sánh với `correct_answer` mặc định là chuỗi rỗng.
- `backend-service/app/schemas/progress.py:112` cho phép `question_id` bất kỳ và đáp án rỗng.
- Tái hiện bằng gọi hàm thật `_validate_answer` với Lesson có một câu `real`, gửi ID `not-a-real-question`, loại `fill_blank`, đáp án `''`: kết quả `(True, '', 'Keep practicing!', None)`.
- Route answer không kiểm tra thêm câu hỏi có thuộc bài hay không; kết quả này đi vào tăng số câu đúng và XP của attempt. Dùng các ID giả khác nhau có thể làm sai điểm, tiến độ và điều kiện thưởng. Chưa chạy khai thác qua HTTP+DB vì DB local không có.
- Cần từ chối ID không thuộc bài trước khi chấm; không dùng phép so sánh mặc định để chấp nhận câu không tồn tại.

### P2 — API ôn từ tính tiến độ theo số từ chờ ôn

- `backend-service/app/routes/vocabulary.py:635` lấy `len(due_vocab) / 20` làm `progress_percentage`.
- 20 từ chờ ôn, chưa học từ nào → 100%; ôn hết hàng đợi → 0%. Cùng dữ liệu nhưng đổi query `limit` cũng đổi tiến độ.
- Nên tính từ số từ đã ôn hôm nay hoặc đổi tên trường nếu đây là tỷ lệ lấp đầy hàng đợi. Flutter datasource hiện chủ yếu lấy danh sách items, nên chưa xác nhận lỗi này đang hiện trên UI.

### P2 — Nhánh gợi ý dự phòng ưu tiên sai thứ tự

- `backend-service/app/services/recommendation_service.py:178` ghép candidates theo course → lesson → vocab → video.
- `backend-service/app/routes/recommendations.py:74` khi ranker không hoạt động lấy trực tiếp `candidates[:limit]`, trong khi ghi chú nói due-review-first.
- Nếu có đủ khóa học, không có từ cần ôn nào được trả về trong top-K. Không có key AI_ADMIN_API_KEY cũng kích hoạt nhánh này.
- Cần quy tắc fallback rõ ràng và test khi nhiều khóa học cùng tồn tại với từ đến hạn.

### P2 — Chống gửi đáp án trùng chưa bảo vệ yêu cầu đồng thời

- `backend-service/app/routes/learning.py:675` đọc attempt không khóa; dòng 692 kiểm tra câu đã trả lời rồi mới insert.
- `backend-service/app/models/progress.py:217` không có unique constraint cho `(lesson_attempt_id, question_id)`; migration baseline chỉ có index thường.
- Hai request cùng lúc có thể cùng vượt qua kiểm tra và tạo hai bản ghi. Answer cũng có thể chạy song song với complete, vì answer không dùng cùng cơ chế khóa attempt.
- Đây là rủi ro xác định qua mã nguồn, chưa tái hiện đồng thời bằng PostgreSQL trong lượt này.

## Kiểm thử thực chạy

### Flutter

Chạy `flutter test --no-pub --reporter compact` cho:

- `test/features/vocabulary`
- `test/features/learning`
- `test/features/progress`
- `test/features/gamification`
- `test/features/achievements`
- `test/features/level`

Kết quả: **460 passed, 1 skipped**, exit 0. Đây là unit/widget/provider test, không phải E2E gọi backend thật.

### Backend

- Chạy nhóm 20 file bao phủ vocabulary, learning, progress, streak, challenge, achievement, leaderboard, placement, recommendations và admin publish/validation.
- **55 passed, 5 errors**, dừng theo `--maxfail=5`. Cả 5 lỗi ở bước chuẩn bị DB; kết nối PostgreSQL localhost:5432 bị từ chối kể cả sau khi cho phép kết nối ngoài sandbox. Những test phía sau chưa được chạy.
- Chạy riêng 5 file không cần DB: `test_fsrs_scheduler_service.py`, `test_proficiency_functional.py`, `test_recommendation_client.py`, `test_vocabulary_crud_quality.py`, `test_achievement_system.py`.
- Kết quả: **117 passed**, exit 0.
- Không cộng hai đợt backend thành tổng số test duy nhất vì có thể có ca trùng nhau.

Lệnh pytest thông thường ban đầu không import được Settings do cấu hình local: ALLOWED_HOSTS không parse được và LEARNER_STATE_INTERNAL_TOKEN_PREVIOUS_EXPIRES_AT là chuỗi rỗng. Các đợt sau dùng runner tạm trong /private/tmp để bỏ nạp dotenv và cung cấp cấu hình test riêng, không sửa file .env hay mã nguồn.

Log tạm: `/private/tmp/lexilingo-api-audit-flutter.log`, `/private/tmp/lexilingo-api-audit-pytest.log`, `/private/tmp/lexilingo-api-audit-unit.log`, `/private/tmp/lexilingo-api-audit-probe.log`.

## Thứ tự cần làm tiếp

1. Sửa chấm câu hỏi không tồn tại, thêm regression test qua HTTP+DB.
2. Khóa attempt khi answer và bổ sung ràng buộc câu hỏi duy nhất sau khi xử lý dữ liệu cũ, kiểm thử request đồng thời.
3. Sửa ý nghĩa tiến độ ôn từ và thứ tự gợi ý fallback.
4. Khôi phục môi trường PostgreSQL test, chạy các bộ API+DB còn lại.
5. Bổ sung E2E: học bài → điểm/XP → tiến độ → streak → nhiệm vụ → huy hiệu → leaderboard; lưu từ → ôn → lịch ôn; placement → chọn khóa → roadmap; admin duyệt/xuất bản → người học thấy nội dung.
