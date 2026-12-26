# 02 — Vấn đề & hạng mục cải thiện (backlog hợp nhất)

Ngày 2026-12-25 · mã nguồn `origin/dev` @ `fbd20ab1`.

Bản công khai này chỉ giữ các mục đã đóng và các mục cải thiện chức năng còn mở. Các mục về bảo mật, vận hành production và rủi ro pháp lý còn mở được giữ ở bản nội bộ, nên số BL có chỗ trống. Cột **Nguồn** ghi mã phụ lục của bản nội bộ (A1 học tập, A2 gamification/auth, A3 AI service, A4 nội dung/admin, A5 hạ tầng, PROD production); ALG = [04](04_THUAT_TOAN_CHIEN_LUOC.md).

## Trạng thái sau đợt vá P0 (cập nhật 2026-12-25)

| BL | Trạng thái | PR | Ghi chú |
|---|---|---|---|
| BL-001 | Đã đóng | #1215 | Placement chỉ đặt working level; chỉ level exam nâng certified. Placement cũ đã chứng nhận: `scripts/report_placement_certifications.py` (D-012). |
| BL-002 | Đã đóng (bản sửa nhanh) | #1201, #1224 | Ẩn đáp án section trượt, không ra lại câu trong 30 ngày, cooldown 24h → 72h → 7 ngày, tối đa 2 cấp mỗi đề. CAT (UPG-04) vẫn mở. |
| BL-003 | Đã đóng | #1215, #1224 | Khoá user → sitting; placement khoá profile. |
| BL-004 | Đã đóng | #1229 | `enforce_llm_quota` cho mọi route LLM, chung bộ đếm `llm.free_tier`; `/ai/trace-cag/analyze` chỉ admin; guard phân loại route LLM. |
| BL-005 | Đã đóng | #1218 | Book id theo mẫu catalog, đủ chunk mới trả milestone, ngân sách tính cả số lần lẫn XP. |
| BL-006 | Đã đóng | #1222 | Quiz news/sách chỉ là activity; level lấy ở server. |
| BL-007 | Đã đóng | #1234 | Thời gian học lấy từ mốc server; giá trị client bị kẹp. |
| BL-008 | Đã đóng (cần owner cấu hình) | #1238 | `/auth/apple` trả 503 tới khi có `APPLE_CLIENT_IDS`; thu hồi token khi xoá tài khoản là D-023. |
| BL-009, BL-036 | Đã đóng | #1228 | Link `.me` từ `APP_PUBLIC_URL`; email chuẩn hoá khi kiểm farm. Apex redirect làm hỏng App Links (D-022, owner). |
| BL-010 | Đã đóng | #1217 | Keyset + index CONCURRENTLY + cờ Redis. |
| BL-012 | Đã đóng một phần (cần owner cấu hình) | #1237 | Xét `expires_at`, webhook RevenueCat. Danh sách quyền lợi và text sách vẫn mở (D-016); webhook cần `REVENUECAT_WEBHOOK_SECRET` (D-009). |
| BL-030 | Đã đóng | #1239 | Ngày của người học theo múi giờ riêng từ 2026-12-28 17:00 UTC (mặc định Asia/Ho_Chi_Minh); league vẫn theo tuần UTC. Sau mốc này không rollback về image cũ hơn. |
| BL-043, BL-046, BL-047 | Đã đóng | #1236 | Ollama chỉ khi bật; warm-up/health chỉ admin; `llama-cpp` ra khỏi image (3,51 → 3,4 GB). |

Guard kiến trúc mới (#1221 và các PR trên): hằng số chỉ định nghĩa một lần, chỉ bài thi nâng certified level, thời lượng do client khai phải có chặn trên, mọi route LLM phải được phân loại, premium chỉ quyết ở một chỗ, khoá hàng ở route exam, ngày của người học chỉ qua `learner_time`.

**Ưu tiên:** P0 là việc nên làm trước, vì đụng tới tính trung thực của chứng nhận, doanh thu, một blocker phát hành hoặc lãng phí tài nguyên dễ sửa. P1 là việc của 1–2 sprint tới. P2 là việc cải thiện dần. **Công:** S ≤ 1 ngày · M 2–5 ngày · L > 1 tuần.

**Bảng chú giải nhanh** cho người không chuyên. Tên hàm, file và endpoint trong bảng giữ nguyên để lập trình viên tra được.

| Thuật ngữ | Nghĩa |
|---|---|
| Certified level | Trình độ CEFR đã được bài thi xác nhận; rank và trần rank đọc giá trị này |
| Working level | Trình độ người học đang học, có thể tự chọn |
| Placement | Bài kiểm tra xếp lớp đầu vào |
| Level exam | Bài thi lên cấp, để nâng certified level |
| CAT | Bài kiểm tra thích ứng: câu sau khó hay dễ tuỳ câu trước, dừng khi đủ chắc chắn về trình độ |
| IRT / Elo | Phương pháp ước lượng cùng lúc độ khó của câu hỏi và năng lực người học từ dữ liệu trả lời |
| FSRS | Thuật toán xếp lịch ôn tập theo đường cong quên |
| Shadow | Tính năng chạy và ghi số liệu nhưng không ảnh hưởng tới người dùng |
| Flag | Cờ cấu hình để bật hoặc tắt tính năng |
| Beat job | Tác vụ chạy định kỳ do Celery beat lên lịch |
| Keyset pagination | Phân trang theo khoá cuối của trang trước thay vì `OFFSET`, nên không phải quét lại các trang đầu |
| Index | Chỉ mục giúp database tìm dòng nhanh hơn |
| Swap | Phần RAM bị đẩy xuống đĩa khi thiếu bộ nhớ; đọc lại chậm hơn RAM nhiều lần |
| Replica | Bản chạy song song của một service |
| Rollback | Quay lại phiên bản trước |
| Migration | Thay đổi cấu trúc database |
| RPO | Lượng dữ liệu tối đa có thể mất nếu sự cố xảy ra, tính bằng thời gian kể từ bản backup gần nhất |
| PITR / WAL | Cơ chế khôi phục database về một thời điểm bất kỳ, dựa trên việc lưu liên tục nhật ký ghi |
| p50 / p95 | Thời gian phản hồi mà 50% / 95% request nhanh hơn |
| 5xx / 502 | Mã lỗi phía máy chủ; 502 là gateway không gọi được service phía sau |
| Webhook | Server bên thứ ba (ví dụ RevenueCat) tự gọi vào backend khi có sự kiện như huỷ hay hoàn tiền |
| Opt-out | Người dùng đã tắt nhận thông báo |
| Four-eyes | Quy tắc hai người: người đề xuất không được tự duyệt |
| Free tier / quota | Gói miễn phí của nhà cung cấp và giới hạn số lượt gọi kèm theo |
| SSE | Cơ chế server đẩy dữ liệu từng phần về client (dùng cho chat stream) |
| Contextual bandit | Thuật toán vừa thử vừa học, chọn phương án theo bối cảnh dựa trên kết quả đã quan sát |
| A/B test | So sánh hai phương án trên hai nhóm người dùng ngẫu nhiên |

---

## P0 — Làm trước

| ID | Miền | Vấn đề | Đề xuất sửa | Công | Nguồn |
|---|---|---|---|:-:|---|
| BL-001 | PRF | **Lần placement đầu tiên đặt luôn certified level.** Đề có 20 câu trắc nghiệm cố định, đáp án hard-code trong `routes/proficiency.py:65-232` (repo public), không xáo đáp án. Ai biết đáp án có thể được chứng nhận C2 ngay, và trần rank mở tới Master. | Placement chỉ đặt **working level**; certified level chỉ do level exam nâng. Về lâu dài, chuyển placement sang dạng CAT, lấy câu từ `question_bank`. | S | A1 P-1, ALG-03 |
| BL-002 | PRF | **Level exam dễ "đoán qua".** Mỗi section có 5 câu, cần 4/5 đúng, được thi lại sau 24 giờ, trang kết quả hiện đáp án, và câu cũ được dùng lại. Người đoán mò có khoảng 38% cơ hội qua một section sau 30 lần thi. Người đúng trình độ vẫn trượt khoảng 26% số lần. | Sửa nhanh: không hiện đáp án, không dùng lại câu đã ra, cooldown tăng dần, mỗi section ≥ 10 câu. Sau đó làm CAT có dừng tuần tự (UPG-04). | M | ALG-04, UPG-04 |
| BL-003 | PRF | Hai request nộp level exam song song đều được chấm, nên thực chất là hai lần thử (`level_exam.py:38-42`). `/start` cũng có race tương tự. Placement cũng có race ở bước xác định "lần đầu". | `SELECT … FOR UPDATE` hoặc `UPDATE … WHERE status='in_progress' RETURNING` | S | A1 P-2, P-3 |
| BL-004 | AI | **Lách giới hạn Free 30 lượt chat/ngày.** Giới hạn chỉ áp cho `/lexi/*`. Ba endpoint `/api/v1/chat/messages`, `/topics/.../messages[/stream]` và `/ai/trace-cag/analyze` chạy cùng pipeline LLM mà không bị giới hạn, và gateway vẫn mở cả ba. | Gom tất cả về một quota guard dùng chung cho mọi endpoint LLM, thêm test hồi quy (A3 T4). Gỡ `/ai/trace-cag/analyze` khỏi gateway public. | S–M | A3 M1 |
| BL-005 | GAM | **Farm XP bằng milestone sách giả.** `content_xp_policy.py:46,64-71` chấp nhận mọi chuỗi làm book id. Ngân sách đếm số lần thưởng, không đếm XP, nên một script lấy được khoảng 320 XP/giờ (≈7.700/ngày) vào league. | Chỉ trả milestone cho sách có trong catalog **và** khi đã có đủ chunk đọc của chính sách đó. Đổi ngân sách sang tính theo XP. | S | A2 H1 |
| BL-006 | CNT | **Quiz news/sách sinh bằng template** với đáp án nhiễu sai lộ liễu, nhưng vẫn được tính là bằng chứng khách quan. `cefr_level` lại do client gửi (`content_quiz.py:50,202,219`), nên người học có thể tự đẩy điểm Reading lên. | Thêm `news_quiz` và `book_quiz` vào `UNVERIFIED_EXERCISE_TYPES` cho tới khi có generator LLM kèm blind pass. Lấy level từ server. | S | A4 #1 |
| BL-007 | LRN | `time_spent_ms` do client gửi và không có giới hạn trên. Giá trị lớn làm phồng số phút học, có thể tràn cột `Integer` (gây lỗi 500), và bonus "trả lời nhanh" +2 XP cũng dựa vào nó (`schemas/progress.py:117`, `learning.py:792`). | Kẹp mỗi câu trong 0–10 phút; tính thời gian bài học ở server từ `started_at` tới `finished_at`. | S | A1 L-1 |
| BL-008 | AUTH | **Không có Sign in with Apple.** App Store Guideline 4.8 bắt buộc có khi app cho đăng nhập Google/Facebook, nên đây là blocker phát hành iOS. | Thêm `sign_in_with_apple`, endpoint `/auth/apple`, liên kết tài khoản. | M | A2 H3 |
| BL-009 | GAM | **Link giới thiệu trỏ tới `lexilingo.app`**, trong khi App Links và Universal Links chỉ khai báo `lexilingo.me`, nên vòng lan truyền qua giới thiệu không hoạt động. | Đổi sang domain `.me` (`referral.py:83`, `settings_page.dart:1231`). | S | A2 H2 |
| BL-010 | PROD | Beat job `enrich-incomplete-vocabulary` cứ 30 phút lại sort toàn bảng ra đĩa bằng phân trang OFFSET, và lần nào cũng không tìm thấy gì.| `find_incomplete_ids`: đưa điều kiện lọc xuống SQL, dùng keyset pagination, thêm index `(updated_at, id)`. | S | PROD P0-1 |
| BL-012 | PRM | **Premium gần như rỗng.** `require_premium` không có route nào dùng (comment trong `premium_gate.dart` nói sai). Không có webhook RevenueCat. `/entitlements/me` bỏ qua `expires_at`. | Gắn `require_premium` vào các route premium thật. Thêm webhook (huỷ, hoàn tiền, gia hạn). Xét `expires_at`. Định nghĩa rõ quyền lợi của gói. | M | A2 M1 |

## P1 — Sprint tới

### Học tập & đánh giá

| ID | Vấn đề | Đề xuất | Công | Nguồn |
|---|---|---|:-:|---|
| BL-022 | Roadmap và mỗi lần kiểm tra khóa bài đều nạp JSON `content` của cả khóa (`lesson_unlock.py:72-90`). | `defer(Lesson.content)` và đọc `total_exercises` có sẵn. | S | A1 L-5 |
| BL-023 | Câu sai trong bài học không vào sổ lỗi. | Ghi mistake phía server khi `submit_answer` sai, gắn với concept để ôn lại. | S | A1 V-1 |
| BL-024 | Không xóa hay archive được từ đã lưu. | `PATCH`/`DELETE /vocabulary/collection/{id}` và UI tương ứng. | S | A1 V-2 |
| BL-026 | Tim reset về 3 miễn phí khi làm lại, nên Heart Refill gần như vô giá trị. | Quyết định sản phẩm: dùng tim toàn cục hồi theo thời gian, hoặc bỏ hẳn tim. | M | A1 L-12 |
| BL-027 | Hai kho từ vựng phía Flutter (sqflite `VocabWord` và collection backend). | Gộp về một repository; local chỉ làm cache. | M | A1 V-7 |

### Gamification, thông báo, social

| ID | Vấn đề | Đề xuất | Công | Nguồn |
|---|---|---|:-:|---|
| BL-030 | Streak, quest và thưởng hằng ngày tính theo UTC, nên ở Việt Nam ngày mới bắt đầu lúc 07:00 và streak gãy oan. | Tính theo múi giờ của người học (bảng reminder đã có cột `timezone`). | M | A2 M5 |
| BL-034 | Activity feed gần như rỗng vì `create_activity` không có caller nào. Nearby vừa sai vừa có N+1 Redis. | Ghi feed tại các sự kiện (lên cấp, huy hiệu, streak); dùng Redis GEO cho nearby. | M | A2 M7, M8 |
| BL-035 | Thiếu event phễu thương mại, không có A/B test hay remote config. | Định nghĩa bộ event chuẩn (signup, lesson_completed, paywall_viewed, purchase_*); dùng feature flag kiêm A/B nhẹ. | M | A2 M10 |
| BL-036 | Farm referral bằng plus-addressing email. | Chuẩn hóa email (bỏ `+…`, bỏ dấu chấm trong Gmail) trước khi kiểm. | S | A2 M9 |

### AI

| ID | Vấn đề | Đề xuất | Công | Nguồn |
|---|---|---|:-:|---|
| BL-041 | gTTS chặn sự kiện `done` của SSE tới 8 s. | Tách TTS ra khỏi đường găng (gửi `done` trước, audio sau), dùng Piper có cache. | S–M | A3 L1 |
| BL-042 | Diagnosis và generate là hai lượt gọi 27B nối tiếp nhau. | Gộp thành một lời gọi có output có cấu trúc, hoặc định tuyến sang model nhỏ cho câu dễ. | M | A3 L2 |
| BL-043 | Fallback Ollama vẫn được gọi dù cờ tắt, khiến người dùng chờ thêm tới ≈ 30 s. | Kiểm `OLLAMA_ENABLED` trước khi gọi fallback. | S | A3 L6 |
| BL-046 | `/warmup` và `/topics/llm/health` công khai (health lộ URL nội bộ); `learner_profile` do client gửi đi thẳng vào prompt. | Yêu cầu xác thực nội bộ; lấy profile từ backend. | S | A3 S1–S3 |
| BL-047 | `llama-cpp-python` vẫn được build vào image prod cho code đã tắt. | Tách thành extra; bỏ khỏi `Dockerfile.prod`. | S | A3 ME1 |

### Nội dung & quản trị

| ID | Vấn đề | Đề xuất | Công | Nguồn |
|---|---|---|:-:|---|
| BL-074 | Nội dung mỏng: 15 khóa, 259 bài học, 1.320 bài tập (≈ 5 bài tập/bài học), 6 loại bài. | Pipeline sinh nội dung theo lô kèm hàng đợi QA; thêm loại bài (nghe chép, nói, ghép câu…). | L | A4 #18 |
| BL-075 | Báo cáo chất lượng khóa học (level-fit, cân bằng kỹ năng) và content-evidence summary chưa có UI admin. | Thêm trang admin. | S | A4 #7 |

## P2 — Cải thiện dần

| ID | Vấn đề | Đề xuất | Nguồn |
|---|---|---|---|
| BL-084 | App gọi ≈ 15 request khi mở. | Gộp vào `/users/me/bootstrap`; cache các GET public qua Cloudflare. | PROD P2-8, P2-9 |
| BL-085 | `achievement_checker_service` chạy nhiều COUNT tuần tự; có 36 vị trí khả năng N+1. | Gom thành một `GROUP BY`; đo N+1 trước khi sửa. | A5 I-31, I-32 |
| BL-088 | Route backend "béo" (`admin_courses.py` 2.251 dòng, `games.py` 2.148, `learning.py` 1.758); màn Flutter trên 1.800 dòng. | Tách service/widget khi có dịp sửa tới. | A5 I-36, I-37 |
| BL-090 | Tài liệu lệch với code: ARCHITECTURE.md (SM-2, Zustand, LLM local), README, lịch backup ghi trong CLAUDE.md. | Cập nhật. | A5 I-39 |
| BL-091 | Clean Architecture Flutter: 5 provider/page import thẳng lớp data; `proficiency_entity.dart` import Material vào domain; news/podcast/youtube không có tầng domain. | Sửa khi chạm tới các file đó. | A1 F-1, A4 #19 |

---

## Nâng cấp thuật toán (tóm tắt từ [04](04_THUAT_TOAN_CHIEN_LUOC.md))

| ID | Nâng cấp | Ưu tiên | Chạy được với dữ liệu hiện tại? |
|---|---|:-:|---|
| UPG-01 | Elo/IRT online cho độ khó item và năng lực learner, khởi đầu từ nhãn CEFR | P0 | Có (prior từ CEFR) |
| UPG-03 | Chọn bài tập tiếp theo theo kỳ vọng lợi ích học (Birdbrain-lite) kèm Thompson sampling; bắt đầu bằng việc hỏi lại câu sai | P0 | Có |
| UPG-04 | Placement và level exam dạng CAT, dừng tuần tự | P0 | Có, cần hiệu chỉnh item dần |
| UPG-05 | Trình ghép phiên học: trộn ôn đến hạn, bài mới và câu sai cũ | P0 | Có |
| UPG-12 | Thống kê chất lượng item sau khi ra mắt (độ khó, độ phân biệt) | P1 | Có |
| UPG-02 | FSRS-6: bây giờ dùng tham số mặc định, khi có ≈ 5k review thì fit theo quần thể, khi một người có ≈ 400 review thì fit theo từng người | P1 | Một phần |
| UPG-06 | Knowledge tracing (PFA có pooling trước; DKT/SAKT khi có ≈ 1–2k learner) | P1 | PFA: có |
| UPG-07 | Chọn giờ và nội dung thông báo bằng bandit, có nhóm holdout | P1 | Ghi log ngay, học sau |
| UPG-08 | Dự đoán churn kèm can thiệp dựa trên uplift | P1 | Ghi log ngay |
| UPG-10 | Chấm phát âm theo âm vị (GOP), chẩn đoán lỗi phát âm của người Việt | P1 | Cần 300–500 câu có nhãn |
| UPG-09 | Học trọng số recommender bằng bandit, sau đó LTR | P2 | Cần ≈ 50k impression |
| UPG-11 | Hiệu chuẩn LLM khi chấm viết/nói | P2 | Cần nhãn người chấm |
