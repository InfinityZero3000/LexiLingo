# SRS — Đặc tả & kiểm kê chức năng LexiLingo (hiện trạng)

| | |
|---|---|
| Phiên bản tài liệu | 1.0 — 2026-12-25 |
| Mã nguồn được phân tích | `origin/dev` @ `fbd20ab1` |
| Phương pháp | 7 agent phân tích song song, mỗi agent một miền, mọi nhận định đều dẫn `file:line`; điều chưa kiểm chứng được ghi "(chưa chắc chắn)" / [SL] |
| Tài liệu đi kèm | [README](README.md) · [02 — Vấn đề & cải thiện](02_VAN_DE_VA_CAI_THIEN.md) · [04 — Thuật toán & chiến lược](04_THUAT_TOAN_CHIEN_LUOC.md) |

Tài liệu này mô tả **những gì hệ thống đang làm được** (as-is), không phải yêu cầu tương lai. `docs/SRS_LexiLingo_2.0.md` là SRS cho phiên bản kế tiếp (FR-01…FR-09); tài liệu này là đường cơ sở để đo tiến độ của nó.

---

## 1. Giới thiệu

### 1.1 Mục đích
Liệt kê đầy đủ chức năng hiện có của LexiLingo theo mã, mỗi chức năng có mô tả ngắn, actor, mức hoàn thiện, endpoint, file liên quan và test; làm nền cho việc lập kế hoạch, kiểm thử chấp nhận và báo cáo đồ án.

### 1.2 Phạm vi sản phẩm
LexiLingo là ứng dụng học tiếng Anh (chủ yếu cho người Việt) kiểu Duolingo: lộ trình khóa học theo CEFR, bài tập được chấm phía server, ôn tập theo lịch FSRS, gia sư AI "Lexi" (TRACE-CAG), luyện nghe/nói, nội dung đọc/xem (news, sách, podcast, YouTube), IELTS, gamification (XP, streak, rank, league theo cohort, shop/gems), và hai giao diện quản trị (web React + mobile Flutter).

### 1.3 Thành phần hệ thống

| Thành phần | Công nghệ | Vai trò |
|---|---|---|
| `flutter-app/` | Flutter (Android/iOS/Web), Provider, Clean Architecture | App người học + admin mobile |
| `backend-service/` | FastAPI + SQLAlchemy async, PostgreSQL, Redis, Celery worker/beat | Nghiệp vụ: tài khoản, khóa học, chấm điểm, XP, league, shop, IELTS… (≈392 route) |
| `ai-service/` | FastAPI, Groq `qwen3.8-27b`, MiniLM, GLiNER, Kùzu KG, Whisper, Piper/gTTS, MongoDB | Chat Lexi / TRACE-CAG, STT/TTS, chấm viết/nói (shadow), gợi ý, content agent |
| `admin-service/` | React + Vite | Admin web (≈36 trang) |
| `gateway/nginx` | nginx | Gateway duy nhất đang chạy (kong/apim là cấu hình chết) |
| `mcp-server/` | Python stdio | Công cụ cho IDE, không chạy trong runtime app |
| Hạ tầng | docker compose, GHCR + auto-deploy, Vercel (web/admin) | — |

### 1.4 Actor

| Actor | Mô tả |
|---|---|
| Learner | Người học đã đăng nhập (free hoặc premium) |
| Guest | Chưa đăng nhập (trang public, một số endpoint ẩn danh) |
| Admin / Super admin | Quản trị qua web hoặc mobile; quyền theo RBAC (`/admin/rbac/me/permissions`); thao tác tiền/quyền chỉ super admin |
| Partner | Đối tác gọi `/integrations` bằng partner API key |
| System | Celery beat/worker, auto-deploy, backup timer, ai-service spool/agent |

### 1.5 Quy ước mã chức năng

| Tiền tố | Miền | Tiền tố | Miền |
|---|---|---|---|
| LRN | Khóa học, bài học, roadmap, tiến độ | AI-CHAT | Chat Lexi / topic chat |
| PRF | Năng lực, placement, thi lên cấp, CEFR | AI-TCAG | Pipeline TRACE-CAG |
| VOC | Từ vựng, flashcard/FSRS, sổ lỗi, learner state | AI-VOICE | STT, TTS, voice, phát âm |
| EVL | Nghiên cứu hiệu quả học (pre/post-test) | AI-GRADE | Chấm viết/nói, IELTS, lint |
| IEL | IELTS | AI-REC | Gợi ý học tập |
| AUTH | Xác thực, tài khoản, RBAC, thiết bị | AI-AGENT | Agent nền, spool |
| GAM | XP, streak, quest, huy hiệu, rank, league, shop, ví | AI-TRANS | Dịch, content ETL |
| GME | Mini-games | AI-OPS | Vận hành ai-service |
| SOC | Social | CNT | News, sách, podcast, YouTube |
| PRM | Premium / entitlements | CAG | Pipeline nội dung khóa học |
| NTF | Thông báo, nhắc học, email, push | ADM | Quản trị web + mobile |
| ANL | Analytics, product events | MCP / INT | MCP server / tích hợp, partner API |
| OPS / SEC / QA / ARCH | Vận hành / bảo mật / chất lượng / nền tảng | ALG | Thuật toán đang chạy |

**Mức hoàn thiện:** *Hoàn thiện* (chạy end-to-end, có UI, có test) · *Một phần* (thiếu UI, thiếu nhánh, hoặc chỉ một nền tảng) · *Shadow / Flag OFF* (code có nhưng không ảnh hưởng người dùng ở cấu hình mặc định) · *Stub* · *Code chết* (không ai gọi). % là ước lượng của người phân tích, không phải số đo.

---

## 2. Tổng quan mức hoàn thiện

**425 chức năng có mã**, trung bình **≈ 82 %** (trung bình không trọng số của % ước lượng).

| Module | Số chức năng | % TB |
|---|---:|---:|
| LRN | 34 | 91 |
| PRF | 15 | 91 |
| VOC | 21 | 85 |
| EVL | 11 | 84 |
| IEL | 16 | 82 |
| AUTH | 27 | 87 |
| GAM | 25 | 85 |
| GME | 11 | 90 |
| SOC | 8 | 59 |
| PRM | 8 | 59 |
| NTF | 9 | 83 |
| ANL | 8 | 68 |
| AI-CHAT | 18 | 86 |
| AI-TCAG | 22 | 77 |
| AI-VOICE | 8 | 74 |
| AI-GRADE | 8 | 81 |
| AI-REC | 4 | 85 |
| AI-AGENT | 6 | 82 |
| AI-TRANS | 5 | 83 |
| AI-OPS | 9 | 85 |
| CNT | 21 | 81 |
| CAG | 25 | 80 |
| ADM | 38 (+12 mobile) | 83 |
| MCP | 7 | 66 |
| INT | 9 | 82 |
| OPS | 22 | 78 |
| SEC | 14 | 78 |
| QA | 10 | 78 |
| ARCH | 6 | 75 |
| ALG | 22 | — |

## 3. Yêu cầu chức năng — kiểm kê theo module

## Phần A — Học tập cốt lõi (LRN · PRF · VOC · EVL · IEL)

### 1. LRN — Khóa học, bài học, roadmap, tiến độ

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| LRN-01 | Xem danh sách khóa học | Danh sách khóa học đã publish, phân trang, lọc theo language/level; cache public 60 s, phần ghi danh và % tiến độ tính riêng cho từng user | Learner | Hoàn thiện 95% | `GET /courses` | be/routes/courses.py:43; fl/course/presentation/screens/course_list_screen.dart, data/datasources/course_backend_datasource.dart | test_courses_routes.py, test_course_list_progress.py, test_integration_courses_api.py; fl course_list_layout_test, course_provider_test |
| LRN-02 | Xem khóa học đã ghi danh | Các khóa đã ghi danh, sắp theo hoạt động gần nhất, cache theo learner 5 s | Learner | Hoàn thiện 90% | `GET /courses/enrolled` | be/routes/courses.py:138 | test_courses_routes.py, test_learner_view_cache.py; fl course_backend_empty_enrolled_test |
| LRN-03 | Xem chi tiết khóa học | Unit → lesson, trạng thái khóa (tuần tự + prerequisites) và hoàn thành; ẩn lesson không có bài tập | Learner/Guest | Hoàn thiện 95% | `GET /courses/{id}` | be/routes/courses.py:224; fl/course/presentation/screens/course_detail_screen.dart | test_courses_routes.py; fl course_detail_layout_test, course_provider_detail_race_test |
| LRN-04 | Ghi danh khóa học | Idempotent (bắt IntegrityError khi đua), xóa cache learner view và learner card | Learner | Hoàn thiện 100% | `POST /courses/{id}/enroll` | be/routes/courses.py:318; fl/course/domain/usecases/enroll_in_course_usecase.dart | test_courses_routes.py |
| LRN-05 | "Bắt đầu học" (onboarding) | Chọn khóa phù hợp nhất với level, tự ghi danh, trả về lesson đầu tiên chơi được | Learner | Hoàn thiện 90% | `POST /users/me/start-learning` | be/routes/users.py:397; fl/onboarding/* (start_learning_page, start_learning_provider) | test_start_learning.py; fl start_learning_test, onboarding_page_test |
| LRN-06 | Duyệt danh mục khóa học | Danh sách danh mục, chi tiết theo id/slug, khóa học theo danh mục | Learner | Một phần 80% | `GET /categories`, `/categories/{id}`, `/categories/slug/{slug}`, `/categories/{id}/courses` | be/routes/course_categories.py:33-121; fl/course/presentation/screens/category_detail_screen.dart | test_course_categories_routes.py, test_courses_by_category.py; fl category_detail_layout_test |
| LRN-07 | Quản trị danh mục | Tạo/sửa/xóa danh mục | Admin | Hoàn thiện 95% | `POST/PUT/DELETE /categories[/{id}]` | be/routes/course_categories.py:210-292; ad/pages/CategoriesPage.tsx, ad/lib/categoriesApi.ts | test_course_categories_routes.py, test_admin_banner_category_user_rules.py; ad CategoriesPage.test.tsx |
| LRN-08 | Xem roadmap khóa học | Roadmap zigzag kiểu Duolingo: unit, lesson, sao, lock/current/completed, thưởng mốc unit, streak, XP khóa | Learner | Hoàn thiện 95% | `GET /learning/courses/{id}/roadmap` | be/routes/learning.py:1590; fl/learning/presentation/screens/learning_roadmap_screen.dart, painters/roadmap_path_painter.dart | test_learning_routes.py, test_lesson_unlock.py; fl learning_roadmap_layout_test, roadmap_header_test |
| LRN-09 | Mở khóa bài học tuần tự | Lesson bị khóa khi lesson trước chưa pass hoặc thiếu prerequisites; kiểm tra lại ở /start, /content, /audio | System | Hoàn thiện 100% | (nội bộ) | be/services/lesson_unlock.py | test_lesson_unlock.py |
| LRN-10 | Bắt đầu / tiếp tục bài học | Tạo LessonAttempt (3 tim, 3 gợi ý) hoặc resume attempt đang mở; lock user → attempt; 409 nếu lesson rỗng (prod) | Learner | Hoàn thiện 95% | `POST /learning/lessons/{id}/start` | be/routes/learning.py:223; fl/learning/presentation/providers/learning_provider.dart, screens/learning_session_screen.dart | test_learning_routes.py, test_lesson_hearts.py; fl learning_session_start_complete_test |
| LRN-11 | Lấy nội dung bài học (không lộ đáp án) | `_public_exercise` xóa `correct_answer`/`explanation`, xáo option; dictation/listen gắn `audio_url` phía server | Learner | Hoàn thiện 100% | `GET /learning/lessons/{id}/content` | be/routes/learning.py:117-124, 319-389; be/services/option_order.py | test_lesson_answer_secrecy.py, test_no_answer_keys_in_learner_responses.py |
| LRN-12 | Ngữ cảnh bài học cho AI/partner | Nội dung đã lọc khóa đáp án, dùng cho mcp-server/partner | System/Partner | Một phần 70% | `GET /learning/lessons/{id}/context` | be/routes/learning.py:392; mcp-server/resources/lesson_context.py | test_lesson_context_sanitization.py |
| LRN-13 | Audio TTS cho bài nghe | Tổng hợp giọng câu trả lời của dictation/listen_and_choose qua ai-service, rate-limit TTS | Learner | Hoàn thiện 90% | `GET /learning/lessons/{lid}/exercises/{eid}/audio` | be/routes/learning.py:198-220; be/services/audio_rate_limit.py | test_lesson_answer_secrecy.py (một phần) |
| LRN-14 | Nộp câu trả lời & chấm trên server | Chấm theo `type` đã lưu (choice khớp tuyệt đối, free-text chuẩn hóa, matching, speaking theo Levenshtein ≥0.85, free-form writing qua `grade_free_form`), mỗi câu trả lời một lần, trừ tim, ghi QuestionAttempt, phát concept observation | Learner | Hoàn thiện 90% | `POST /learning/attempts/{id}/answer` | be/routes/learning.py:703-849, 1045-1333; be/core/free_form_writing.py | test_learning_routes.py, test_answer_grading_free_text.py, test_lesson_save_conflicts.py, test_spoken_answer_is_not_concept_evidence.py; fl learning_session_contract_test, answer_result_index_test |
| LRN-15 | Tim (hearts) & nạp tim bằng gem | 3 tim cho mỗi attempt; hết tim thì sheet cho chọn nạp (vật phẩm Heart Refill) / làm lại / thoát | Learner | Hoàn thiện 85% | `POST /learning/lessons/{id}/start` (đóng attempt hết tim), shop effect | be/routes/learning.py:254-258, 766-767; be/services/item_effects_service.py:270; fl/learning/presentation/widgets/out_of_hearts_sheet.dart, lesson_hearts_row.dart | test_lesson_hearts.py; fl lesson_hearts_test |
| LRN-16 | Dùng gợi ý | 3 gợi ý miễn phí + Hint Pack; hỏi lại cùng câu không tốn thêm; câu có gợi ý −3 XP; loại gợi ý: loại trừ đáp án / gợi ý chữ | Learner | Hoàn thiện 95% | `POST /learning/attempts/{id}/hint` | be/routes/learning.py:951-1007; be/services/lesson_hints.py; fl/learning/presentation/widgets/lesson_hint.dart | test_lesson_hints.py; fl lesson_hint_test |
| LRN-17 | Hoàn thành bài học | Pass theo `pass_threshold`, XP chỉ cho lần pass đầu (nhân Double XP), ghi ledger, LessonCompletion, % khóa, streak, achievements, gem mốc unit, bằng chứng kỹ năng theo từng ui_type; replay idempotent | Learner | Hoàn thiện 95% | `POST /learning/attempts/{id}/complete` | be/routes/learning.py:1377-1587; be/crud/progress.py; be/services/skill_attribution.py | test_lesson_completion_resilience.py, test_lesson_result_agreement.py, test_me_lessons_completed.py; fl lesson_outcome_screen_test, lesson_complete_model_test |
| LRN-18 | Phần thưởng mốc unit | Thưởng gem khi pass hết unit, hiện trên roadmap | System | Hoàn thiện 95% | (trong complete/roadmap) | be/services/unit_milestones.py; fl/learning/presentation/widgets/unit_milestone.dart | test_unit_milestones.py |
| LRN-19 | Chấm bóng câu viết & đọc to | Gửi bài viết / ghi âm đọc to sang ai-service `/internal/lesson-grade`, lưu `productive_grade`, không thành bằng chứng; giới hạn 300/ngày, rollup theo ngày | System | Shadow-Flag OFF 85% | `POST /learning/attempts/{id}/questions/{qid}/spoken-grade` + background | be/routes/learning.py:820-834, 855-906; be/services/lesson_productive_grading.py, productive_grade_stats.py; fl/learning/presentation/widgets/lesson_speaking_recorder.dart | test_lesson_productive_grading.py, test_productive_grade_stats.py, test_productive_grade_eval.py; fl spoken_grade_upload_test |
| LRN-20 | Phản hồi viết/đọc to cho learner | Nhận xét mang tính formative, không có điểm; chỉ bật khi mode=`feedback` | Learner | Shadow-Flag OFF 80% | `GET /learning/attempts/{id}/feedback` | be/routes/learning.py:909-948; fl/learning/presentation/widgets/productive_feedback_card.dart, domain/usecases/get_productive_feedback_usecase.dart | test_productive_feedback.py; fl productive_feedback_card_test, productive_feedback_provider_test |
| LRN-21 | Bài tập demo khi lesson rỗng | 5 bộ bài cố định, chọn theo hash tiêu đề; chỉ dùng ngoài prod | System (dev) | Code chỉ cho dev | (trong start/content/answer) | be/routes/learning.py:426-700, 1078-1092 | test_learning_routes.py (gián tiếp) |
| LRN-22 | Tiến độ tổng quan | Tổng XP, khóa học, lesson, 7 ngày gần nhất, cache 30 s gắn ngày UTC | Learner | Hoàn thiện 95% | `GET /progress/me` | be/routes/progress.py:80; fl/progress/presentation/screens/my_progress_screen.dart | test_progress_routes.py, test_progress_summary.py; fl progress_dashboard_test |
| LRN-23 | Tiến độ theo khóa | Chi tiết theo unit (chỉ khi đã ghi danh) | Learner | Hoàn thiện 90% | `GET /progress/courses/{id}` | be/routes/progress.py:187; fl/progress/domain/usecases/get_course_progress_usecase.dart | test_progress_routes.py |
| LRN-24 | Tiến độ tuần | 7 ngày: XP, lesson, phút học, ngày đạt mục tiêu, streak | Learner | Hoàn thiện 95% | `GET /progress/weekly` | be/routes/progress.py:239; fl/progress/presentation/widgets/xp_line_chart.dart | test_weekly_progress_and_course_cache.py; fl xp_line_chart_test |
| LRN-25 | Streak (xem/cập nhật/đóng băng/khôi phục/nhận thưởng ngày) | Có trong progress router; nghiệp vụ chi tiết thuộc báo cáo Gamification | Learner | Hoàn thiện 90% | `GET /progress/streak`, `POST /progress/streak/{update,freeze,restore,claim-daily-reward}` | be/routes/progress.py:339-768; be/services/streak_service.py; fl/progress/presentation/providers/streak_provider.dart | test_progress_routes.py, test_streak_read_consistency.py; fl streak_provider_* |
| LRN-26 | Banner quảng bá | Banner đang chạy theo vị trí (theo audience), admin CRUD + upload ảnh | Learner/Admin | Hoàn thiện 95% | `GET /banners/active`, `GET/POST/PUT/DELETE /banners` | be/routes/banners.py; fl/home/presentation/providers/promo_banner_provider.dart; ad/pages/AdsPage.tsx | test_banner_crud.py, test_banner_perf_user_request.py, test_banner_upload.py; ad AdsPage.test.tsx |
| LRN-27 | Bootstrap màn hình chính | Gộp 9 section (user, level, streak, weekly, enrolled, challenges, wallet, xp, proficiency) trong 1 request | Learner | Hoàn thiện 95% | `GET /users/me/bootstrap` | be/routes/bootstrap.py; be/services (run_sections) | test_bootstrap_route.py, test_bootstrap_bundle.py |
| LRN-28 | Kế hoạch hôm nay / Home | Màn Home: Next-up hero, Today plan, continue learning, quick actions, mở khóa dần (progressive unlock) — client tự ghép | Learner | Hoàn thiện 90% | (dùng LRN-27, LRN-22) | fl/home/presentation/pages/home_page.dart, today_plan_page.dart, domain/progressive_unlock.dart | fl today_plan_models_test, progressive_unlock_test, continue_learning_card_test, home_responsive_test… |
| LRN-29 | Practice Lab | Hub luyện tập: ôn từ, mistakes, IELTS, games, Lexi, podcast/news | Learner | Hoàn thiện 90% | (điều hướng) | fl/practice/presentation/pages/practice_lab_page.dart | fl practice_lab_page_test, practice_lab_recommendation_test |
| LRN-30 | Admin: CRUD course/unit/lesson/exercise | Kiểm tra shape bài tập (422 nêu rõ bài lỗi), `_apply_lesson_update` dùng chung | Admin | Hoàn thiện 90% | `/admin/courses|units|lessons[/{id}]`, `PUT /admin/lessons/{id}/content` | be/routes/admin_courses.py:362-1130; be/models/course.py (`exercise_shape_problems`); ad/pages/CoursesPage.tsx, UnitsPage.tsx, LessonsPage.tsx, LessonExercisesPage.tsx | test_exercise_shape.py, test_admin_generate_exercises.py; ad *Page.test.tsx |
| LRN-31 | Admin: cổng publish & duyệt lesson | `course_readiness` (playable, review, AI evidence, can-do, licence, level fit, item quality), duyệt từng lesson hoặc hàng loạt, `CoursePublishRecord` | Admin | Hoàn thiện 90% | `GET /admin/courses/{id}/publish-readiness`, `POST /admin/lessons/{id}/review`, `POST /admin/courses/{id}/lessons/review-bulk` | be/services/content_evidence.py; be/routes/admin_courses.py:549,731,1130 | test_course_publish_gate.py, test_cefr_level_fit.py, test_cefr_level_policy.py |
| LRN-32 | Admin: AI sinh bài tập | Groq/qwen sinh bản nháp có provenance, blind-answer, lint | Admin | Hoàn thiện 85% | `POST /admin/lessons/{id}/generate-exercises` | be/routes/admin_courses.py:1192; be/services/exercise_generation_service.py | test_exercise_generation_service.py, test_generate_exercises_*.py |
| LRN-33 | Admin: nhập khóa học (open catalog, practice import, bulk) | Mọi đường nhập đều vào trạng thái draft | Admin | Hoàn thiện 85% | `/admin/courses/open/*`, `/admin/courses/practice/*`, `/admin/courses/bulk-import` | be/routes/admin_courses.py:605-876 | test_open_courses.py, test_course_content_import.py |
| LRN-34 | Admin: chất lượng khóa học / tổng hợp evidence | Báo cáo chất lượng theo khóa, tổng hợp evidence | Admin | Hoàn thiện 80% | `GET /admin/courses/{id}/quality`, `GET /admin/content-evidence/summary` | be/routes/admin_course_quality.py, admin_content_evidence.py; ad/pages/ContentQaQueuePage.tsx | test_audit_course_repair.py; ad ContentQaQueuePage.test.tsx |

### 2. PRF — Năng lực, placement, thi lên cấp, CEFR

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| PRF-01 | Xem hồ sơ năng lực | Level đang học + level chứng nhận, `level_verified`, điểm kỹ năng (bỏ speaking/writing vì chưa đo), overall có trọng số, tiến độ lên level (chỉ để hiển thị) | Learner | Hoàn thiện 95% | `GET /proficiency/profile` | be/routes/proficiency.py:273; be/services/proficiency_service.py; fl/level/presentation/widgets/proficiency_card.dart, proficiency_radar_chart.dart | test_proficiency_routes.py, test_proficiency_functional.py; fl proficiency_card_test, proficiency_entity_test |
| PRF-02 | Ghi nhận kết quả từ client | Chỉ tính hoạt động (SkillDailyStat.attempts), tối đa 50/lần, bỏ news/book quiz | Client (voice) | Hoàn thiện 100% | `POST /proficiency/record-exercises` | be/routes/proficiency.py:388; fl core/services/skill_event_recorder.dart | test_proficiency_routes.py, test_proficiency_api_integration.py |
| PRF-03 | Lịch sử thay đổi level | initial / promotion / self_set | Learner | Hoàn thiện 90% | `GET /proficiency/history` | be/routes/proficiency.py:415; fl/level/presentation/widgets/level_history_timeline.dart | fl level_history_test |
| PRF-04 | Tự chọn level đang học | Chọn lên hoặc xuống; level chứng nhận giữ nguyên; tăng epoch, cập nhật learner card | Learner | Hoàn thiện 100% | `PUT /proficiency/level` (và `level` trong `PUT /users/me`) | be/routes/proficiency.py:469; be/services/cefr_level_service.py; fl/level/presentation/widgets/cefr_level_picker.dart | fl cefr_level_picker_test, level_sync_test |
| PRF-05 | Lấy đề placement | 20 câu cố định A1→C2, không có khóa đáp án | Learner | Hoàn thiện 70% | `GET /proficiency/placement-test` | be/routes/proficiency.py:65-232, 503; fl/level/presentation/pages/placement_test_page.dart | fl placement_test_page_back_test, placement_test_payload_test |
| PRF-06 | Nộp placement | Bắt buộc trả lời đủ, chấm có trừ phần đoán mò (`chance_corrected_percentage`); lần đầu đặt cả 2 level, làm lại chỉ nâng level đang học | Learner | Hoàn thiện 85% | `POST /proficiency/placement-test/submit` | be/routes/proficiency.py:530-665 | test_placement_guessing.py, test_placement_floor.py, test_onboarding_profile.py; fl placement_test_provider_test |
| PRF-07 | Kiểm tra điều kiện thi lên cấp | ready / in_progress / cooldown (24 h sau khi trượt hoặc bỏ dở) / no_questions / max_level | Learner | Hoàn thiện 95% | `GET /proficiency/level-exam/eligibility` | be/routes/level_exam.py:69; be/services/level_exam_service.py:286 | test_level_exam.py; fl level_exam_provider_test |
| PRF-08 | Bắt đầu / tiếp tục bài thi lên cấp | Mỗi level phía trên một section 5 câu MCQ, ưu tiên câu chưa gặp, 90 s/câu | Learner | Hoàn thiện 90% | `POST /proficiency/level-exam/start` | be/routes/level_exam.py:81; be/services/level_exam_service.py:150 | test_level_exam.py; fl level_exam_page_test |
| PRF-09 | Nộp bài thi lên cấp | Chấm trên server; chứng nhận level cao nhất qua chuỗi section pass liên tiếp; section không chấm được → void | Learner | Hoàn thiện 85% | `POST /proficiency/level-exam/{id}/submit` | be/routes/level_exam.py:124-221 | test_level_exam.py |
| PRF-10 | Xem kết quả thi + đáp án | Chỉ khi bài đã đóng | Learner | Hoàn thiện 95% | `GET /proficiency/level-exam/{id}/result` | be/routes/level_exam.py:224 | test_level_exam.py |
| PRF-11 | Cập nhật điểm kỹ năng (EMA) | Mỗi bài một bước EMA, có `evidence_ceiling`, độ khó điều chỉnh độ dài bước, chỉ nhận bằng chứng khách quan; ghi SkillDailyStat | System | Hoàn thiện 95% | (nội bộ) | be/services/exercise_evidence.py, proficiency_service.py | test_proficiency_functional.py, test_skill_attribution.py |
| PRF-12 | Đổi level CEFR (một điểm ghi) | `apply_level_change` + `publish_level_change` (history, rank, epoch, cache) | System | Hoàn thiện 100% | (nội bộ) | be/services/cefr_level_service.py | test_cefr_level_policy.py, test_level_exam.py |
| PRF-13 | Snapshot điểm hàng tuần / dọn ExerciseAttempt | `snapshot_skill_scores` (trend 7d/30d), prune sau 90 ngày | System | Hoàn thiện 90% | (Celery beat) | be/tasks/skill_history.py | (chưa chắc chắn — không thấy test tên riêng) |
| PRF-14 | Thưởng gem theo mốc level | Nhận gem trong sheet XP pill | Learner | Hoàn thiện 95% | `GET /gamification/level-rewards`, `POST …/{level}/claim` | be/services/level_rewards.py; fl/level/presentation/widgets/level_rewards_sheet.dart | test_level_rewards.py; fl level_rewards_sheet_test |
| PRF-15 | Admin: ngân hàng câu hỏi & đề | CRUD QuestionItem/TestExam (nguồn câu cho thi lên cấp), bulk import | Admin | Hoàn thiện 85% | `/admin/questions*`, `/admin/test-exams*` | be/routes/admin_courses.py:1948-2190; ad/pages/ContentLabPage.tsx, ad/components/QuestionPicker.tsx | ad ContentLabPage.test.tsx |

### 3. VOC — Từ vựng, flashcard, sổ lỗi, concept, learner state

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| VOC-01 | Duyệt / tìm từ trong danh mục | Danh sách, đếm, chi tiết, chỉ từ có định nghĩa dùng được | Learner | Hoàn thiện 90% | `GET /vocabulary/items`, `/items/count`, `/items/{id}` | be/routes/vocabulary.py:251-360; be/crud/vocabulary.py; fl/vocabulary/presentation/widgets/all_words_view.dart | test_vocabulary_browse.py, test_vocabulary_catalog*.py; fl all_words_view_test |
| VOC-02 | Phiên bản danh mục (revision) | Token count+sum(updated_at) để client xóa cache; không cần auth | Client | Hoàn thiện 85% | `GET /vocabulary/items/revision` | be/routes/vocabulary.py:146-177 | test_vocabulary_live.py |
| VOC-03 | Từ của ngày | Chọn từ có tính toán ngày theo kích thước danh mục; bản cá nhân hóa `/me` | Learner | Một phần 80% | `GET /vocabulary/word-of-day`, `/word-of-day/me` | be/routes/vocabulary.py:180-250; fl/vocabulary/presentation/screens/word_of_day_screen.dart, widgets/word_of_day_card.dart | test_vocabulary_discovery.py, test_vocabulary_user_words.py; fl word_of_day_screen_test |
| VOC-04 | Từ gợi ý để học | Danh sách học theo level | Learner | Hoàn thiện 85% | `GET /vocabulary/study` | be/routes/vocabulary.py:216 | test_vocabulary_effectiveness_ranking.py |
| VOC-05 | Bộ sưu tập của tôi | Danh sách từ đã lưu, lọc theo status | Learner | Hoàn thiện 90% | `GET /vocabulary/collection` | be/routes/vocabulary.py:362; fl/vocabulary/presentation/pages/vocab_library_page.dart | test_vocabulary_routes.py, test_vocabulary_isolation.py |
| VOC-06 | Thêm từ vào bộ sưu tập | Theo `vocabulary_id` | Learner | Hoàn thiện 95% | `POST /vocabulary/collection` | be/routes/vocabulary.py:440 | test_vocabulary_routes.py |
| VOC-07 | Lưu nhanh từ ở mọi nơi | Từ chat/news/youtube/course: chuẩn hóa, tra định nghĩa và audio, khóa theo từ, idempotent, lưu lại sau 10 phút thì đưa về due, ghi ngữ cảnh; web có hàng đợi pending theo user | Learner | Hoàn thiện 90% | `POST /vocabulary/collection/quick-save` | be/routes/vocabulary.py:493-631; be/services/vocabulary_audio.py; fl core/services/quick_save_vocabulary_service.dart, core/widgets/quick_save_word_sheet.dart | test_vocabulary_quick_save_resave.py, test_vocabulary_enrichment.py; fl quick_save_vocabulary_service_test |
| VOC-08 | Danh sách từ đến hạn ôn | Theo next_review_date, tự seed từ cơ bản lần đầu, % mục tiêu ngày (20 cố định) | Learner | Hoàn thiện 90% | `GET /vocabulary/due` | be/routes/vocabulary.py:704-754; fl/vocabulary/due_vocabulary_count.dart, widgets/daily_review_card.dart | test_vocabulary_review_progress.py; fl daily_review_card_test |
| VOC-09 | Ôn flashcard (tự chấm) | Hard/Good/Easy → `self_grade`: chỉ đổi lịch FSRS, không đổi mastery; XP cố định 10 khi đến hạn + cách lần trước 20 h, tối đa 30 thẻ mới/ngày, idempotent theo `review_id` | Learner | Hoàn thiện 95% | `POST /vocabulary/review/{user_vocabulary_id}` | be/routes/vocabulary.py:781-947; be/crud/vocabulary.py:712-799; fl/vocabulary/presentation/screens/flashcard_review_screen.dart, providers/flashcard_provider.dart | test_vocabulary_routes.py, test_vocabulary_review_progress.py, test_fsrs_scheduler_service.py |
| VOC-10 | Quiz ôn từ | Quiz trắc nghiệm do client sinh từ bộ sưu tập, kết quả quy ra quality rồi gửi như self-grade | Learner | Một phần 75% | dùng `POST /vocabulary/review/{id}` | fl/vocabulary/presentation/providers/quiz_provider.dart:438-470, screens/quiz_review_screen.dart | fl session_fx_test (một phần) |
| VOC-11 | Luyện phát âm từ | Proxy audio (≤20 MB) sang ai-service, trả sao/nhãn; không ghi điểm (đúng thiết kế) | Learner | Hoàn thiện 85% | `POST /vocabulary/pronunciation/evaluate` | be/routes/vocabulary.py:636-701; fl/vocabulary/presentation/screens/vocabulary_speaking_practice_screen.dart | test_vocabulary_routes.py; fl pronunciation_evaluation_model_test |
| VOC-12 | Thống kê từ vựng | Đếm theo status, số đến hạn, XP, streak tốt nhất | Learner | Hoàn thiện 90% | `GET /vocabulary/stats` | be/routes/vocabulary.py:952; be/crud/vocabulary.py:802 | test_vocabulary_routes.py |
| VOC-13 | Bộ thẻ (decks) | Tạo/liệt kê/xóa deck, thêm/bớt từ, kiểm tra quyền sở hữu | Learner | Hoàn thiện 90% | `POST/GET /vocabulary/decks`, `GET/POST /decks/{id}/items`, `DELETE /decks/{id}`, `DELETE /decks/{id}/items/{uvid}` | be/routes/vocabulary.py:982-1160; fl/vocabulary/presentation/widgets/new_deck_composer.dart | test_vocabulary_routes.py; fl create_deck_dialog_test |
| VOC-14 | Xóa / lưu trữ từ khỏi bộ sưu tập | — | Learner | **Không có** (status ARCHIVED tồn tại nhưng không endpoint nào ghi) | — | be/models/vocabulary.py (VocabularyStatus.ARCHIVED) | — |
| VOC-15 | Sổ lỗi sai | Liệt kê (open/reviewed/all), upsert theo `client_id`, đánh dấu đã ôn, mở lại, xóa; offline queue phía client; game tự ghi phía server | Learner | Một phần 75% | `GET/POST /mistakes`, `PATCH /mistakes/{id}/review|reopen`, `DELETE /mistakes/{id}` | be/routes/mistakes.py; be/services/mistake_notebook_service.py, game_completion_service.py:139; fl/mistakes/* | test_mistakes_routes.py, test_game_mistake_notebook.py; fl mistake_notebook_repository_test, _remote_datasource_test, _page_test |
| VOC-16 | Concept đến hạn (hợp nhất) | Concept vocab/grammar/mission đến hạn, nhãn suy từ id | Learner | Code chết phía client 50% | `GET /concepts/due` | be/routes/concepts.py | test_learning_eval_routes.py (chỉ kiểm tra loại `eval:`) |
| VOC-17 | Engine delta-FSRS (`delta-fsrs-v5`) | Mastery theo delta-rule (có trọng số giãn cách), lịch FSRS (R(t) theo luật lũy thừa), `FORMAT_CONFIDENCE`, `SCHEDULE_ONLY_FORMATS`; concept `eval:` vẫn chạy v3 | System | Hoàn thiện 90% | (nội bộ: `record_concept_observation`) | be/services/learner_state.py | test_fsrs_scheduler_service.py, test_learner_state_migration.py, test_learning_effectiveness_eval.py |
| VOC-18 | API learner-state nội bộ | ai-service đọc overlay (batch-get ≤60 id) và đẩy observation chat (lưu `source="chat"`, không đổi mastery) | System (ai-service) | Shadow-Flag OFF 90% | `POST /internal/learner-state/batch-get`, `POST /internal/learner-state/observations:batch` | be/routes/learner_state.py; be/schemas/learner_state.py | test_learner_state_cleanup_task.py, test_rate_limit_fail_closed.py |
| VOC-19 | Learner card nội bộ | Hồ sơ gọn (level, kỹ năng, khóa đang học/gợi ý) cho Lexi | System (ai-service) | Hoàn thiện 90% | `GET /internal/learner-card/{user_id}` | be/routes/learner_card.py | integration/test_learner_card_route.py |
| VOC-20 | Từ vựng local (sqflite) | Kho `VocabWord` trên thiết bị song song với bộ sưu tập backend (quick-save sheet, YouTube, Lexi) | Learner | Một phần 70% | — | fl/vocabulary/data/datasources/vocab_local_data_source.dart, providers/vocab_provider.dart, di/vocab_di.dart | fl vocab_word_translation_test |
| VOC-21 | Admin: quản lý từ vựng & ngữ pháp | CRUD + bulk import từ vựng, ngữ pháp | Admin | Hoàn thiện 85% | `/admin/vocabulary*`, `/admin/grammar*` | be/routes/admin_courses.py:1325-1945; ad/pages/VocabularyPage.tsx | test_vocabulary_crud_quality.py; ad VocabularyPage.test.tsx |

### 4. EVL — Nghiên cứu hiệu quả học tập (Pre/Post-test)

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| EVL-01 | Trạng thái nghiên cứu | Giai đoạn, đồng ý, các lần làm bài, practice, campaign window | Learner | Hoàn thiện 90% | `GET /learning-eval/status` | be/routes/learning_eval.py:64; be/services/learning_eval_study.py, learning_eval_campaign.py; fl/learning_eval/presentation/pages/learning_eval_page.dart, widgets/learning_eval_home_card.dart | test_learning_eval_routes.py, test_learning_eval_campaign.py; fl learning_eval_test |
| EVL-02 | Đồng ý tham gia | Lưu phiên bản consent; phân nhóm concept (practice/control) theo từng learner, ghi một lần | Learner | Hoàn thiện 95% | `POST /learning-eval/consent` | be/routes/learning_eval.py:69; be/services/learning_eval_study.py (`stratified_assignment`) | test_learning_eval_study.py |
| EVL-03 | Rút khỏi nghiên cứu | `stop` (giữ dữ liệu) / `delete` (xóa) | Learner | Hoàn thiện 90% | `POST /learning-eval/withdraw` | be/routes/learning_eval.py:80 | test_learning_eval_routes.py |
| EVL-04 | Bắt đầu Pre/Post-test | Đề 30 câu (MCQ + câu gõ), `items_snapshot` giữ đáp án | Learner | Hoàn thiện 90% | `POST /learning-eval/{pre|post}/start` | be/routes/learning_eval.py:91 | test_learning_eval_study.py |
| EVL-05 | Nộp bài Pre/Post | Chấm theo snapshot; đáp án Pre bị ẩn tới khi nộp Post; Pre tạo state `eval:` cho concept practice | Learner | Hoàn thiện 90% | `POST /learning-eval/attempts/{id}/submit` | be/routes/learning_eval.py:103 | test_learning_eval_study.py, test_learning_eval_routes.py |
| EVL-06 | Xem kết quả một lần làm bài | Có điều kiện reveal | Learner | Code chết phía client 60% | `GET /learning-eval/attempts/{id}/result` | be/routes/learning_eval.py:120 | test_learning_eval_routes.py |
| EVL-07 | Luyện tập concept nghiên cứu | Câu kế tiếp / chấm, dừng 24 h trước khi Post mở | Learner | Hoàn thiện 85% | `GET /learning-eval/practice/next`, `POST /learning-eval/practice/answer` | be/routes/learning_eval.py:136-152; be/services/learning_eval_practice_bank.py | test_learning_eval_study.py |
| EVL-08 | Báo cáo phân tích pre-registered | Hake g, Cohen d, bootstrap, randomisation test; CPU nặng chạy trong `asyncio.to_thread` | Admin | Một phần 60% | `GET /admin/learning-eval/report` | be/routes/learning_eval.py:155-181; be/services/learning_eval_analysis.py, learning_eval_report.py | test_learning_eval_analysis.py (logic) |
| EVL-09 | Nhắc lịch nghiên cứu | Mail/push nhắc theo giai đoạn | System | Shadow-Flag OFF | (Celery) | be/services/learning_eval_reminders.py | (chưa chắc chắn) |
| EVL-10 | Script seed đề & đánh giá offline | 15 cặp concept đẳng cấu, eval từ DB/simulate/AA | Admin (CLI) | Hoàn thiện 90% | — | be/services/learning_effectiveness_eval.py; scripts/seed_learning_eval_exams.py, eval_learning_outcomes.py | test_learning_effectiveness_eval.py |
| EVL-11 | Bảng outcomes cho admin (delayed retention, ERR_k, productive grading) | North-star: retention trễ ≥7 ngày, CI Wilson | Admin | Hoàn thiện 85% | `GET /admin/analytics/learning-outcomes` | be/routes/analytics.py; ad/components/LearningOutcomesPanel.tsx | (thuộc analytics) |

### 5. IEL — IELTS

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| IEL-01 | Danh sách đề IELTS | Đề đã publish, lọc test_type/skill_scope, tóm tắt (số section, số câu, thời lượng) | Learner | Hoàn thiện 90% | `GET /ielts/tests` | be/routes/ielts.py:134; fl/ielts/presentation/pages/ielts_tests_page.dart | integration/test_ielts_flow.py; fl ielts_preview_test |
| IEL-02 | Xem trước đề | Đề đã xóa khóa đáp án + transcript, gắn giấy phép/nguồn của passage | Learner | Hoàn thiện 95% | `GET /ielts/tests/{id}` | be/routes/ielts.py:69-162; fl/ielts/presentation/widgets/ielts_preview_sheet.dart, ielts_passage_attribution.dart | test_ielts_provenance.py; fl ielts_passage_attribution_test |
| IEL-03 | Bắt đầu / tiếp tục làm bài | Resume attempt đang mở của cùng đề | Learner | Hoàn thiện 85% | `POST /ielts/tests/{id}/start` | be/routes/ielts.py:165-208; fl/ielts/presentation/pages/ielts_sitting_page.dart | fl ielts_history_resume_test, ielts_provider_lifecycle_test |
| IEL-04 | Tự lưu câu trả lời | Merge mỗi 20 s phía client | Learner | Hoàn thiện 90% | `PATCH /ielts/attempts/{id}/answers` | be/routes/ielts.py:218-236; fl/ielts/presentation/providers/ielts_provider.dart:157 | integration/test_ielts_flow.py |
| IEL-05 | Listening (nghe audio, trả lời) | Audio do admin upload; client phát bằng just_audio | Learner | Một phần 75% | (trong IEL-03/04) | fl/ielts/presentation/pages/ielts_sitting_page.dart:~430 | fl ielts_audio_browser_test |
| IEL-06 | Reading | Passage + nhóm câu | Learner | Hoàn thiện 85% | (trong IEL-03/04) | fl ielts_sitting_page.dart | fl ielts_reading_layout_test |
| IEL-07 | Speaking (ghi âm → transcript) | Ghi âm, Whisper STT qua voice datasource, rồi chấm như văn bản | Learner | Một phần 55% | ai-service STT + IEL-04 | fl/ielts/data/services/ielts_speaking_recorder.dart; ielts_sitting_page.dart:927-1010 | fl ielts_speaking_recorder_test, ielts_speaking_transcript_test, ielts_recording_errors_test |
| IEL-08 | Writing | Ô soạn bài | Learner | Hoàn thiện 85% | (trong IEL-04) | fl ielts_sitting_page.dart | — |
| IEL-09 | Nộp bài + chấm khách quan | Listening/Reading chấm theo khóa, quy band ngay; Writing/Speaking xếp hàng `IeltsGrading` pending | Learner | Hoàn thiện 80% | `POST /ielts/attempts/{id}/submit` | be/routes/ielts.py:327-426; be/services/ielts_scoring.py | test_ielts_scoring.py, integration/test_ielts_flow.py |
| IEL-10 | Chấm AI Writing/Speaking (nền) | BackgroundTask tuần tự, gọi `grade_ielts_submission`, rồi chốt band tổng | System | Một phần 70% | (BackgroundTasks) | be/routes/ielts.py:239-324; be/services/ielts_service.py | test_ielts_scoring.py (logic band) |
| IEL-11 | Xem kết quả | Band từng kỹ năng, review câu, chấm theo tiêu chí, feedback | Learner | Hoàn thiện 90% | `GET /ielts/attempts/{id}/result` | be/routes/ielts.py:429-477; fl/ielts/presentation/pages/ielts_result_page.dart | fl ielts_result_page_test |
| IEL-12 | Lịch sử làm bài | 20 lần gần nhất | Learner | Hoàn thiện 85% | `GET /ielts/attempts` | be/routes/ielts.py:480-511 | fl ielts_history_resume_test |
| IEL-13 | Admin: CRUD đề + validate + xóa có bảo vệ | `ensure_ielts_test_deletable`, kiểm tra có publish được không | Admin | Hoàn thiện 85% | `GET/POST/PUT/DELETE /admin/ielts/tests[/{id}]`, `POST /admin/ielts/tests/{id}/validate` | be/routes/admin_ielts.py:183-316; ad/pages/IeltsTestsPage.tsx | test_ielts_provenance.py, integration/test_ielts_flow.py; ad IeltsTestsPage.test.tsx |
| IEL-14 | Admin: xem attempts | Danh sách attempts theo đề | Admin | Hoàn thiện 80% | `GET /admin/ielts/attempts` | be/routes/admin_ielts.py:319 | integration/test_ielts_flow.py |
| IEL-15 | Admin: upload audio Listening | ≤20 MB, kiểm tra MIME/đuôi, tên ngẫu nhiên | Admin | Hoàn thiện 85% | `POST /admin/ielts/upload-audio` | be/routes/admin_ielts.py:368-408 | test_request_body_limit.py |
| IEL-16 | Sinh đề Reading từ passage mở | Passage ghim theo manifest, qwen sinh câu hỏi, blind pass, ≥40 câu sống sót, lưu draft | Admin (CLI) | Hoàn thiện 80% | — | scripts/generate_ielts_paper.py; be/services/ielts_paper_builder.py | test_generate_ielts_paper.py |

## Phần B — Tài khoản, Gamification, Game, Social, Premium, Thông báo, Analytics (AUTH · GAM · GME · SOC · PRM · NTF · ANL)

### 1. AUTH — Xác thực, tài khoản, RBAC

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| AUTH-01 | Đăng ký email/mật khẩu | Tạo user local, bcrypt, tặng starter gems, gửi mail xác minh | Learner | Hoàn thiện 95% | `POST /auth/register` | be/routes/auth.py:213, be/services/auth_service.py; fl/features/auth/presentation/pages/register_page.dart | t/test_auth_routes.py |
| AUTH-02 | Đăng nhập email | JWT access + refresh (family), lockout khi sai nhiều, chống timing (dummy hash) | Learner | Hoàn thiện 95% | `POST /auth/login` | be/routes/auth.py:344, be/core/login_lockout.py; fl/…/login_page.dart | t/test_login_lockout.py, test_auth_routes.py |
| AUTH-03 | Refresh token xoay vòng | Refresh dùng một lần, phát hiện reuse → thu hồi cả family, grace cho 2 tab, rút ngắn vòng đời cho admin | System | Hoàn thiện 95% | `POST /auth/refresh` | be/routes/auth.py:393; fl/core (refreshBackendToken là caller duy nhất) | t/test_refresh_token_family.py, test_refresh_token_lifetime.py, ft/…/shared_tab_session_test.dart |
| AUTH-04 | Đăng xuất | Thu hồi family refresh + blacklist access token | Learner | Hoàn thiện 95% | `POST /auth/logout` | be/routes/auth.py:549, be/core/token_blacklist.py; fl/features/auth/presentation/user_session_sync.dart | t/test_auth_routes.py, ft/…/user_session_sign_out_reset_test.dart |
| AUTH-05 | Đăng nhập Google (Firebase) | Xác minh ID token Firebase, tạo/ghép tài khoản | Learner | Hoàn thiện 90% | `POST /auth/google` | be/routes/auth.py:595, be/core/firebase_auth.py | t/test_password_login_with_social.py |
| AUTH-06 | Đăng nhập / liên kết Facebook | Login FB + link FB vào tài khoản hiện có, luồng merge | Learner | Hoàn thiện 90% | `POST /auth/facebook`, `POST /auth/facebook/link` | be/routes/auth.py:758,788 | ft/…/facebook_merge_flow_test.dart |
| AUTH-07 | Sign in with Apple | Không tồn tại | Learner | Không có 0% | — | — (pubspec chỉ có google_sign_in, flutter_facebook_auth) | — |
| AUTH-08 | Xác minh email | Token có mục đích + email binding; lần đầu cấp session | Learner | Hoàn thiện 95% | `POST /auth/verify-email`, `POST /auth/resend-verification`, `/resend-verification/me` | be/routes/auth.py:251,314,1021; fl/…/verify_email_page.dart, email_verification_pending_page.dart | t/test_email_link_lifecycle.py, test_email_unverified_refusal.py |
| AUTH-09 | Sửa email chưa xác minh | Đổi email khi chưa verify (có giới hạn) | Learner | Hoàn thiện 90% | `POST /auth/change-unverified-email` | be/routes/auth.py:276 | t/test_auth_routes.py |
| AUTH-10 | Quên / đặt lại mật khẩu | Token 60 phút gắn fingerprint hash mật khẩu (dùng 1 lần), revoke mọi session, mail thông báo | Learner | Hoàn thiện 90% | `POST /auth/forgot-password`, `POST /auth/reset-password` | be/routes/auth.py:900,953; fl/…/forgot_password_page.dart, reset_password_page.dart | t/test_email_link_lifecycle.py |
| AUTH-11 | Đổi mật khẩu | Khi đã đăng nhập | Learner | Hoàn thiện 90% | `POST /auth/change-password` | be/routes/auth.py:855 | t/test_auth_routes.py |
| AUTH-12 | Admin login bằng mã + OTP | Đăng nhập admin web: code + OTP email, cookie session cho admin web | Admin | Hoàn thiện 90% | `POST /auth/admin/login`, `/admin/request-otp`, `/admin/verify-otp` | be/routes/auth.py:1112,1301,1340; adm/LoginPage.tsx | t/test_admin_roles_and_sessions.py, adm LoginPage.test.ts |
| AUTH-13 | Hồ sơ cá nhân (xem/sửa) | `GET/PUT /users/me`, đổi level làm việc qua writer duy nhất | Learner | Hoàn thiện 85% | `GET/PUT /users/me`, `GET /auth/me` | be/routes/users.py:129,146; fl/features/profile/presentation/pages/edit_profile_screen.dart | t/test_users_routes.py |
| AUTH-14 | Upload avatar | Sniff magic bytes JPEG/PNG/WebP, ≤2 MB, lưu disk `/app/data/media` | Learner | Hoàn thiện 90% | `POST /users/me/avatar` | be/routes/users.py:210 | t/test_user_avatar_upload.py |
| AUTH-15 | Vô hiệu hoá tài khoản (soft delete) | Cần sign-in gần đây, revoke token | Learner | Hoàn thiện 90% | `DELETE /users/me` | be/routes/users.py:245 | t/test_users_routes.py |
| AUTH-16 | Xoá vĩnh viễn (GDPR) | Hard delete toàn bộ dữ liệu | Learner | Hoàn thiện 90% | `DELETE /users/me/permanent` | be/routes/users.py:268; fl/features/auth/presentation/providers/auth_provider.dart:833 | t/test_users_routes.py |
| AUTH-17 | Thống kê cá nhân / level đầy đủ / tuần | Stats, level-full, weekly activity, start-learning, bootstrap gộp Home+Profile | Learner | Hoàn thiện 90% | `GET /users/me/stats`, `/me/level-full`, `/me/weekly-activity`, `POST /me/start-learning`, `GET /users/me/bootstrap` | be/routes/users.py:320-396, be/routes/bootstrap.py | t/test_users_routes.py |
| AUTH-18 | Thiết bị (đăng ký FCM) | Upsert theo `device_id`, giao starter push đang chờ | Learner/System | Hoàn thiện 85% | `POST /devices`, `DELETE /devices/{id}` | be/routes/devices.py:51,144; fl/core/services/firebase_messaging_service.dart | t/test_devices_routes.py, test_devices_upsert.py |
| AUTH-19 | Cài đặt người dùng | Reminder prefs, ngôn ngữ trả lời Lexi, legal page | Learner | Hoàn thiện 85% | `GET/PUT /users/me/reminder-preferences` | be/routes/reminders.py; fl/features/user/presentation/pages/settings_page.dart | t/test_reminder_preferences_app_payload.py |
| AUTH-20 | RBAC: vai trò & quyền | Tạo/xoá role tuỳ chỉnh (super admin), gán quyền cho role level 1, `me/permissions` | Admin | Hoàn thiện 90% | `/admin/rbac/roles*`, `/admin/rbac/permissions`, `/admin/rbac/me/permissions` | be/routes/rbac.py; adm/RolesPermissionsPage.tsx, AdminManagementPage.tsx | t/test_admin_rbac_security.py |
| AUTH-21 | Audit log admin | Danh sách, facets, export CSV, dashboard | Admin | Hoàn thiện 90% | `/admin/rbac/audit-logs`, `/facets`, `/export`, `/dashboard` | be/routes/rbac.py:287-407, be/core/admin_audit_middleware.py; adm/LogsPage.tsx | adm LogsPage.test.tsx |
| AUTH-22 | Quản lý người dùng (admin) | List/chi tiết/sửa/role/status/xoá vĩnh viễn/activity/bulk/gift (idempotency key, audit) | Admin | Hoàn thiện 90% | `/admin/users*` (9 route) | be/routes/user_management.py; adm/UserManagementPage.tsx; fl/features/admin/features/users | t/test_admin_user_safety.py, test_admin_user_activity.py |
| AUTH-23 | Hỗ trợ người dùng (ví, XP ledger, inventory, entitlement) | Xem/điều chỉnh ví, cấp/thu premium thủ công | Admin | Hoàn thiện 90% | `/admin/users/{id}/wallet*`, `/xp-transactions`, `/inventory`, `/entitlements*` | be/routes/admin_user_support.py | t/test_admin_user_support.py |
| AUTH-24 | Admin mobile (mượn session learner) | Panel admin trong app, không có login riêng | Admin | Hoàn thiện 85% | (dùng API admin) | fl/features/admin | ft/features/admin |
| AUTH-25 | Universal/App links | assetlinks.json + AASA cho `lexilingo.me` | System | Hoàn thiện 80% | `GET /.well-known/assetlinks.json`, `/.well-known/apple-app-site-association` | be/routes/well_known.py; fl/core/services/deep_link_service.dart | t/test_well_known_routes.py |
| AUTH-26 | Huỷ đăng ký email | Token HMAC theo category, trang HTML | Learner | Hoàn thiện 95% | `GET/POST /email/unsubscribe` | be/routes/email_unsubscribe.py, be/services/email_unsubscribe.py | t/test_email_unsubscribe.py |
| AUTH-27 | Rate limit phân tán | Redis Lua, fail-closed cho route nhạy cảm (auth, /xp/award, claim quest) | System | Hoàn thiện 85% | middleware | be/core/middleware.py:27-110 | t/test_rate_limit_per_user.py |

---

### 2. GAM — Gamification (XP, streak, quest, huy hiệu, rank, league, shop, ví)

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| GAM-01 | Cộng XP nội dung | Server định giá theo `source_id` (chunk 5 phút, milestone sách, podcast guid), ngân sách 4/15' & 16/60' | Learner | Hoàn thiện 80% | `POST /xp/award` | be/routes/xp.py:109, be/services/content_xp_policy.py, be/services/xp_service.py; fl/core/services/content_time_tracker.dart | t/test_content_xp_policy.py, test_xp_routes.py |
| GAM-02 | Sổ cái XP (ledger) | `XPTransaction` khử trùng lặp theo source_id, `record_xp_reward` / `award_xp_transaction`, `record_daily_activity` là điểm ghi sổ duy nhất | System | Hoàn thiện 95% | (nội bộ) | be/services/xp_service.py, be/services/streak_service.py | t/test_xp_service.py, test_daily_xp_agreement.py, test_xp_leaderboard_entries.py |
| GAM-03 | Hồ sơ XP & hoạt động nội dung | Level số, multiplier, phút đọc/nghe/xem theo nguồn | Learner | Hoàn thiện 90% | `GET /xp/profile`, `GET /xp/content-activity` | be/routes/xp.py:171,266; fl/features/progress (tab Content) | t/test_xp_routes.py |
| GAM-04 | Streak (xem/cập nhật) | Tính theo ngày UTC, cộng streak khi có XP/lesson/review | Learner | Hoàn thiện 85% | `GET /progress/streak`, `POST /progress/streak/update` | be/routes/progress.py:339,433, be/services/streak_service.py | t/test_streak_service.py, test_streak_update_guard.py, test_streak_from_xp.py |
| GAM-05 | Streak freeze | Dùng 1 freeze cho 1 ngày lỡ (khoá hàng Streak) | Learner | Hoàn thiện 90% | `POST /progress/streak/freeze` | be/routes/progress.py:511 | t/test_streak_service.py |
| GAM-06 | Khôi phục streak | 3 lần/tháng, **miễn phí** | Learner | Hoàn thiện 85% | `POST /progress/streak/restore` | be/routes/progress.py:591 | t/test_streak_read_consistency.py |
| GAM-07 | Thưởng đăng nhập hằng ngày | Chu kỳ 7 ngày 5→50 gems, cần có DailyActivity hôm nay | Learner | Hoàn thiện 90% | `POST /progress/streak/claim-daily-reward` | be/routes/progress.py:680 | t/test_gamification_concurrency_invariants.py |
| GAM-08 | Daily quests | 4-5 quest/ngày, đúng 1 quest content, tiến độ đọc từ XPTransaction | Learner | Hoàn thiện 90% | `GET /challenges/daily`, `POST /challenges/daily/{id}/claim` | be/routes/challenges.py:527,729; fl/core/network/api_client.dart (cache) | t/test_challenges_routes.py, test_daily_challenges_cache.py |
| GAM-09 | Thưởng hoàn thành mọi quest | +XP +10 gems, unique constraint chống claim đôi | Learner | Hoàn thiện 90% | `POST /challenges/daily/bonus/claim` | be/routes/challenges.py:621 | t/test_challenges_routes.py |
| GAM-10 | Thành tựu / huy hiệu | Catalog, của tôi, gần đây, kiểm tra; trả XP qua `award_xp_transaction` (uncapped), có rarity | Learner | Hoàn thiện 90% | `GET /gamification/achievements`, `/me`, `/recent`, `POST /achievements/check` | be/routes/gamification.py:80-188, be/core/achievement_catalog.py; fl/features/achievements | t/test_achievement_system.py, test_achievements_e2e.py, test_achievement_xp.py; ft/features/achievements |
| GAM-11 | Admin quản lý thành tựu | CRUD achievement + upload badge | Admin | Hoàn thiện 90% | `/admin/achievements*` | be/routes/admin_gamification.py:45-185; adm/AchievementsPage.tsx | t/test_badge_upload_permissions.py, adm AchievementsPage.*.test |
| GAM-12 | Rank tier | `min(tier theo level số, tier CEFR chứng nhận cho phép)`, không bao giờ hạ | System | Hoàn thiện 95% | (trong `/users/me`, `/leaderboard/me`) | be/services/rank_service.py, scripts/recompute_ranks.py | t/test_recompute_ranks.py |
| GAM-13 | Bảng xếp hạng tuần (league cohort) | Cohort ≤30 theo tier, chỉ tính base XP, xem cohort/tier | Learner | Hoàn thiện 90% | `GET /gamification/leaderboard`, `GET /gamification/leaderboard/me` | be/routes/gamification.py:381,464; fl/features/gamification/presentation/screens/leaderboard_screen.dart | ft/…/gamification_provider_leaderboard_race_test.dart, league_card_next_rank_test.dart |
| GAM-14 | Tổng kết league tuần | Celery mỗi giờ, trả 50/30/20/10 gems, điều kiện hợp lệ, giữ lại khi > 5000 XP, ghi ActivityFeed | System | Hoàn thiện 90% | beat `settle_weekly_leagues` | be/services/league_settlement.py; fl/…/league_ceremony_screen.dart | t/test_league_settlement.py |
| GAM-15 | Bảng XP (Games) | Đọc chung `LeaderboardEntry` của tuần | Learner | Hoàn thiện 90% | `GET /xp/leaderboard` | be/routes/xp.py:332 | t/test_xp_leaderboard_entries.py |
| GAM-16 | Ranking agent | Job admin tính lại rank/achievement theo lô: tạo/apply/cancel/retry | Admin | Hoàn thiện 85% | `/admin/ranking-agent/jobs*` | be/routes/ranking_agent.py, be/services/ranking_agent/; adm/RankingAgentPage.tsx | t/test_ranking_agent_*.py |
| GAM-17 | Ví gems & lịch sử | Số dư, lịch sử (prune sau 365 ngày) | Learner | Hoàn thiện 95% | `GET /gamification/wallet`, `/wallet/history` | be/routes/gamification.py:299,319, be/crud/gamification.py (WalletCRUD); fl/…/wallet_screen.dart, wallet_history_screen.dart | t/test_gem_economy_db.py; ft/…/gamification_provider_wallet_test.dart |
| GAM-18 | Shop & mua vật phẩm | Registry loại item, bundle, khoá ShopItem + user, giới hạn quantity 1-99 | Learner | Hoàn thiện 85% | `GET /gamification/shop`, `/item-types`, `POST /shop/purchase` | be/routes/gamification.py:523-590, be/core/shop_catalog.py; fl/…/shop_screen.dart | t/test_shop_purchase_race.py, test_shop_item_registry.py; ft/…/shop_*_test.dart |
| GAM-19 | Inventory & dùng vật phẩm | Double XP, freeze, hint, heart, power-up game (id idempotent mỗi lần chạm), equip avatar | Learner | Hoàn thiện 90% | `GET /gamification/inventory`, `POST /inventory/use`, `/inventory/game-use/{use_id}`, `/inventory/avatar/equip` | be/routes/gamification.py:628-740, be/services/item_effects_service.py; fl/…/shop_inventory_sheet.dart | t/test_item_effects_service.py, test_item_effects_game_powerups.py |
| GAM-20 | Admin shop | CRUD item, kiểm tra theo registry | Admin | Hoàn thiện 90% | `/admin/shop*` | be/routes/admin_gamification.py:222-367; adm/ShopPage.tsx | t/test_shop_catalog.py, adm ShopPage.test.tsx |
| GAM-21 | Starter reward | 100 gems khi tạo tài khoản + popup + push | Learner/System | Hoàn thiện 90% | `GET /gamification/rewards/starter/pending`, `POST /rewards/starter/seen` | be/services/starter_reward_service.py; fl/…/starter_reward_dialog | ft/…/starter_reward_test.dart |
| GAM-22 | Thưởng mốc level | Gems theo level số, claim 1 lần (UserRewardGrant) | Learner | Hoàn thiện 95% | `GET /gamification/level-rewards`, `POST /level-rewards/{level}/claim` | be/services/level_rewards.py; fl/features/level/data/datasources/level_rewards_data_source.dart | t/test_level_rewards.py |
| GAM-23 | Referral | Mã 8 ký tự, claim trong 7 ngày sau đăng ký, 50+50 gems, trần 10/ngày cho người giới thiệu | Learner | Một phần 70% | `GET /referral/my-code`, `POST /referral/claim/{code}` | be/routes/referral.py; fl/…/settings_page.dart:1231, deep_link_service.dart | t/test_referral_routes.py, test_referral_claim_db.py |
| GAM-24 | Sổ gems admin & giới hạn | Hạn mức gems admin được cấp, xem lịch sử cấp | Admin | Hoàn thiện 90% | `GET/PUT /admin/gem-limits`, `GET /admin/gem-grants` | be/routes/admin_gem_ledger.py; adm/GemLedgerPage.tsx | t/test_gem_limits.py |
| GAM-25 | Mua gói gems bằng tiền thật | Không tồn tại | Learner | Không có 0% | — | — | — |

---

### 3. GME — Mini-games

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| GME-01 | Word Scramble | Phiên protocol 2, không gửi đáp án | Learner | Hoàn thiện 90% | `GET /games/word-scramble?protocol=2` | be/routes/games.py:1227; fl/features/games/presentation/screens/word_scramble_screen.dart, word_scramble_review_screen.dart | t/test_game_protocol2.py |
| GME-02 | Matching | Ghép cặp, mất item sau 3 lần sai | Learner | Hoàn thiện 90% | `GET /games/matching` | be/routes/games.py:1315; fl/…/matching_game_screen.dart | t/test_game_protocol2.py |
| GME-03 | Spelling Bee | Kèm audio item | Learner | Hoàn thiện 90% | `GET /games/spelling-bee`, `GET /games/sessions/{id}/items/{item}/audio` | be/routes/games.py:1401,1784; fl/…/spelling_bee_screen.dart | t/test_games_routes.py |
| GME-04 | Hangman | Hint do server tính | Learner | Hoàn thiện 90% | `GET /games/hangman`, `POST /sessions/{id}/hint` | be/routes/games.py:1474,1769; fl/…/hangman_screen.dart | t/test_game_protocol2.py |
| GME-05 | Fill-blank | Điền chỗ trống | Learner | Hoàn thiện 90% | `GET /games/fill-blank` | be/routes/games.py:1545; fl/…/fill_blank_screen.dart | t/test_games_routes.py |
| GME-06 | Grammar Quiz | Reward key = prompt + đáp án + options đã sắp xếp | Learner | Hoàn thiện 90% | `GET /games/grammar-quiz` | be/routes/games.py:1622, be/core/advanced_game_questions.py; fl/…/grammar_quiz_screen.dart | t/test_games_routes.py |
| GME-07 | Chấm từng câu trên server | attempt/resolve (skip, timeout), thuần hàm | System | Hoàn thiện 95% | `POST /games/sessions/{id}/attempt`, `/resolve` | be/services/game_play_service.py | t/test_game_scoring_service.py |
| GME-08 | Hoàn tất phiên & XP | Chấm theo `outcomes` server, thời gian tối thiểu 1 s/item (sàn 5 s), chồng lấn → practice_only, suy giảm `xp >> k` trong 24h | System | Hoàn thiện 90% | `POST /games/sessions/{id}/complete` | be/routes/games.py:1820-1925 | t/test_game_farming.py, test_score_multiplier_xp.py |
| GME-09 | Power-up trong game | reveal_hint, pair_swap, translate_hint, time_freeze… tính trên server | Learner | Hoàn thiện 90% | `POST /gamification/inventory/game-use/{use_id}` | be/services/item_effects_service.py | t/test_item_effects_game_powerups.py; ft/…/gamification_provider_powerups_test.dart |
| GME-10 | Danh mục & hub game | Danh mục, độ khó | Learner | Hoàn thiện 90% | `GET /games/categories` | be/routes/games.py:2125; fl/…/games_hub_screen.dart, game_result_screen.dart | t/test_game_difficulty.py |
| GME-11 | Lỗi sai vào sổ tay & FSRS | Từ sai trong game vào mistake notebook, lịch FSRS | System | Hoàn thiện 85% | (trong complete) | be/services/game_fsrs_service.py | t/test_game_mistake_notebook.py, test_game_fsrs_service.py |

---

### 4. SOC — Social

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| SOC-01 | Follow / unfollow | Unique constraint chống trùng; follow tạo notification in-app | Learner | Hoàn thiện 80% | `POST /gamification/users/{id}/follow`, `POST /users/{id}/unfollow` | be/routes/gamification.py:778,1099, be/crud/gamification.py:574; fl/features/social/presentation/providers/social_provider.dart | t/test_social_follow_race.py |
| SOC-02 | Danh sách followers/following | Phân trang, cờ `is_following` | Learner | Một phần 75% | `GET /gamification/users/{id}/followers`, `/following` | be/routes/gamification.py:815,853; fl/…/social_screen.dart | t/test_gamification_routes.py |
| SOC-03 | Activity feed | Hoạt động của người mình follow + của mình | Learner | Một phần 35% | `GET /gamification/feed` | be/routes/gamification.py:891, be/crud/gamification.py:726 | t/test_gamification_routes.py:586 |
| SOC-04 | Gợi ý bạn bè | Điểm tương đồng (CEFR, XP, ngôn ngữ, mutual) trên ≤80+ user cập nhật gần nhất | Learner | Một phần 70% | `GET /gamification/users/suggestions` | be/crud/gamification.py:784 | t/test_gamification_routes.py:603 |
| SOC-05 | Tìm người dùng | ILIKE theo username/display_name | Learner | Một phần 70% | `GET /users/search` | be/routes/users.py:286, be/crud/user.py:29 | t/test_public_search_limits.py (một phần) |
| SOC-06 | Người học gần đây (Nearby) | Toạ độ làm tròn 0.01° (~1,1 km), TTL 6 giờ trong Redis, opt-in qua Geolocator | Learner | Một phần 60% | `POST /gamification/users/location`, `GET /users/nearby` | be/routes/gamification.py:966,1020; fl/…/social_provider.dart:390-430 | Không có test riêng |
| SOC-07 | Hồ sơ công khai của người khác | Không tồn tại: chạm vào user không mở được gì, không xem được huy hiệu hay streak của bạn | Learner | Không có 0% | — | — | — |
| SOC-08 | Thông số social trên profile | Số followers/following | Learner | Hoàn thiện 80% | (từ profile) | fl/features/profile/presentation/widgets/profile_page/social_stats_row.dart | ft/features/profile |

---

### 5. PRM — Premium / Entitlements

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| PRM-01 | Paywall & mua gói (RevenueCat) | Offerings, purchase, restore; identify user khi đăng nhập | Learner | Hoàn thiện 75% | — (SDK) | fl/features/premium/presentation/screens/paywall_screen.dart, fl/core/services/purchases_service.dart, auth_wrapper.dart:152 | ft/features/premium/paywall_screen_test.dart |
| PRM-02 | Đồng bộ entitlement từ RevenueCat | Server gọi RC REST, bỏ qua payload client; giữ grant admin | System | Hoàn thiện 85% | `POST /entitlements/sync`, `GET /entitlements/me` | be/routes/entitlements.py, be/services/entitlement_service.py, be/services/revenuecat_client.py | t/services/test_entitlement_service.py |
| PRM-03 | Entitlement nội bộ cho ai-service | Token + audience dịch vụ | System | Hoàn thiện 90% | `GET /internal/entitlements/{user_id}` | be/routes/internal_entitlements.py; ai-service/api/clients/entitlement_client.py | (ai-service tests) |
| PRM-04 | Quyền lợi premium thực tế | Duy nhất: bỏ quota chat Lexi miễn phí (ai-service `lexi_chat.py:68`) | Learner | Một phần 30% | — | ai-service/api/routes/lexi_chat.py | — |
| PRM-05 | Gate premium phía backend | `require_premium` tồn tại nhưng **không route nào dùng** | System | Code chết | — | be/core/dependencies.py:321 | t/test_require_premium_dependency.py (chỉ test dependency) |
| PRM-06 | Gate premium phía client | `PremiumGate` (tải sách), `premiumOnly` trong Practice Lab (hiện không item nào bật) | Learner | Một phần 40% | — | fl/core/widgets/premium_gate.dart, fl/features/books/…/book_detail_screen.dart:486, practice_lab_models.dart | — |
| PRM-07 | Admin cấp/thu premium | Grant có hạn, ghi audit | Admin | Hoàn thiện 90% | `/admin/users/{id}/entitlements/grant|revoke` | be/routes/admin_user_support.py:278,320 | t/test_admin_user_support.py |
| PRM-08 | Webhook RevenueCat (gia hạn/hoàn tiền/hết hạn) | Không có; chỉ sync khi client gọi | System | Không có 0% | — | — | — |

---

### 6. NTF — Thông báo, nhắc nhở, email, push

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| NTF-01 | Hộp thư in-app | List, đánh dấu đã đọc, đọc tất cả, xoá | Learner | Hoàn thiện 90% | `GET/DELETE /notifications`, `PATCH /{id}/read`, `/read-all`, `DELETE /{id}` | be/routes/notifications.py; fl/features/notifications | ft/features/notifications/* |
| NTF-02 | Push FCM | Multicast ≤500, kênh Android theo loại, tag thay thế | System | Hoàn thiện 75% | — | be/services/push_notification_service.py; fl/core/services/firebase_messaging_service.dart | t/test_push_notification_service.py; ft/…/push_permission_test.dart |
| NTF-03 | Nhắc ôn FSRS | Quét định kỳ, theo giờ địa phương, push/email | System | Hoàn thiện 90% | beat `scan_fsrs_reminders`; `GET/PUT /users/me/reminder-preferences` | be/services/reminder_service.py, be/routes/reminders.py; fl/…/review_reminder_notification_sync_service.dart | t/test_reminder_service.py, test_notification_reminder_routes.py |
| NTF-04 | Cảnh báo streak sắp mất (push) | Mỗi giờ, buổi tối giờ địa phương, inbox row làm claim | System | Một phần 80% | beat `send_streak_alerts` | be/tasks/streak_reminders.py, be/services/nurture_service.py:124 | t/test_streak_service.py |
| NTF-05 | Email nurture | Kích hoạt, streak risk, weekly summary, nhắc learning-eval | System | Hoàn thiện 85% | beat `nurture.*` | be/services/nurture_service.py, be/services/email_service.py, email_copy.py | t/test_email_templates.py, test_email_undeliverable.py |
| NTF-06 | Word of the Day | Push 08:00 **UTC** cho mọi người | System | Hoàn thiện 75% | beat `send_word_of_day` | be/tasks/word_of_day.py, be/tasks/content_prefetch.py:150 | (chưa thấy test riêng) |
| NTF-07 | Chiến dịch thông báo (AI copy) | Admin tạo job, AI viết copy, segment, apply → push + in-app | Admin | Một phần 75% | `/admin/notification-campaign/jobs*` | be/routes/notification_campaign.py, be/services/notification_campaign/{segmenter,sender,apply}.py; adm/NotificationCampaignPage.tsx | t/test_notification_campaign_*.py (5 file) |
| NTF-08 | Thư giao dịch | Xác minh, reset, đổi mật khẩu, chào mừng; header List-Unsubscribe | System | Hoàn thiện 90% | — | be/services/email_service.py | t/test_email_sender_headers.py, test_special_use_email_responses.py |
| NTF-09 | Push starter reward chờ giao | Gửi khi thiết bị đăng ký lần đầu | System | Hoàn thiện 90% | (trong `POST /devices`) | be/routes/devices.py:30 | ft/…/gamification_provider_starter_reward_test.dart |

---

### 7. ANL — Analytics

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| ANL-01 | Product events | Batch ≤20, allowlist key thuộc tính, ≤2 KB, dedup `(user_id,event_id)`, kích hoạt event worker | Learner/System | Hoàn thiện 85% | `POST /analytics/events` | be/routes/product_events.py, be/schemas/product_events*.py; fl/core/services/analytics_service.dart | t/test_product_events.py |
| ANL-02 | Dashboard KPI admin | KPI, tăng trưởng user, engagement, khoá học phổ biến, funnel hoàn thành | Admin | Hoàn thiện 85% | `GET /admin/analytics/dashboard/*` | be/routes/analytics.py:38-236; adm/EnhancedAdminDashboard.tsx, SuperAdminDashboard.tsx | t/test_analytics.py |
| ANL-03 | Funnel kích hoạt | Từ bảng DB | Admin | Hoàn thiện 85% | `GET /admin/analytics/dashboard/activation-funnel` | be/routes/analytics.py:373; adm/ActivationFunnelPage.tsx | adm ActivationFunnelPage.test.tsx |
| ANL-04 | Learning outcomes | Delayed retention (Wilson CI), ERR_k, productive grading | Admin | Hoàn thiện 85% | `GET /admin/analytics/learning-outcomes` | be/routes/analytics.py:462, be/services/learning_effectiveness_eval.py | t/test_learning_effectiveness_eval.py |
| ANL-05 | Hiệu quả nội dung & từ vựng | content-performance, vocabulary-effectiveness | Admin | Hoàn thiện 80% | `GET /admin/analytics/content-performance`, `/vocabulary-effectiveness` | be/routes/analytics.py:490,573; adm/ContentAnalyticsPage.tsx | t/test_vocabulary_effectiveness_ranking.py |
| ANL-06 | Thống kê công khai | Chỉ đếm người học thật, có ngưỡng tối thiểu, cache | Public | Hoàn thiện 95% | `GET /public/stats` | be/routes/public_stats.py | t/test_public_stats.py; ft/…/welcome_page_stats_test.dart |
| ANL-07 | Sự kiện funnel thương mại (paywall, purchase, signup, lesson, game, league) | Client chỉ phát ~25 event, phần lớn cho chat/recsys/SRS. Không có event paywall/shop/onboarding/league, không có SDK attribution | System | Một phần 30% | — | fl/core/services/analytics_service.dart | — |
| ANL-08 | A/B testing / remote config | Không có hạ tầng | System | Không có 0% | — | — | — |

---

## Phần C — AI Service (AI-CHAT · AI-TCAG · AI-VOICE · AI-GRADE · AI-REC · AI-AGENT · AI-TRANS · AI-OPS)

### 1. Kiểm kê chức năng theo module

#### 1.1 AI-CHAT — Lexi chat, topic chat, phiên/lịch sử

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| AI-CHAT-01 | Tạo phiên Lexi | Tạo session Mongo `lexi_sessions`, kiểm chủ sở hữu | L | Hoàn thiện 95% | `POST /api/v1/lexi/sessions` | `routes/lexi_chat.py:105`, `services/lexi_chat_service.py:580` | `test_lexi_session_management.py`, `test_lexi_session_ownership_retention.py` |
| AI-CHAT-02 | Lexi chat (không stream) | Văn bản hoặc giọng nói (base64 → STT) → TRACE-CAG → sanitize → TTS → lưu Mongo/Redis → observation | L | Hoàn thiện 90% | `POST /api/v1/lexi/chat` | `routes/lexi_chat.py:129`, `lexi_chat_service.py:651` (`run_lexi_pipeline`) | `test_lexi_chat_routes.py`, `test_tracecag_chat_integration.py`, `trace_cag/test_lexi_prompt_grounding.py` |
| AI-CHAT-03 | Lexi chat streaming (SSE) | `ReplyStreamer` gửi bản nháp, heartbeat 2,5 s, sự kiện `done` mang bản cuối, replay theo idempotency | L | Hoàn thiện 90% | `POST /api/v1/lexi/stream` | `routes/lexi_chat.py:266`, `lexi_chat_service.py:1002-1400`, `lexi_reply_stream.py` | `trace_cag/test_lexi_reply_stream.py`, `test_lexi_stream_metrics.py`, `test_stream_failure_modes.py` |
| AI-CHAT-04 | Lịch sử phiên Lexi | Danh sách phiên theo user, tin nhắn (đầy đủ / phân trang / metadata) | L | Hoàn thiện 95% | `GET /lexi/sessions/user/{user_id}`, `GET /lexi/sessions/{id}/messages[/paged|/metadata]` | `routes/lexi_chat.py:380-627` | `test_paged_metadata_endpoints.py`, `test_history_restore_endpoints.py` |
| AI-CHAT-05 | Đổi tên / xoá phiên | Rename, soft-delete | L | Hoàn thiện 95% | `POST /lexi/sessions/{id}/rename`, `POST /lexi/sessions/{id}/delete` | `routes/lexi_chat.py:629,659` | `test_lexi_session_management.py` |
| AI-CHAT-06 | Bộ nhớ dài hạn Lexi | 4 khoá allowlist (tên gọi, nghề, mục tiêu, sở thích), chỉ lưu khi chính người học nói, có tombstone khi "quên" | L | Hoàn thiện 95% | `GET/DELETE /lexi/memory`, `DELETE /lexi/memory/{key}` | `services/lexi_memory.py`, Flutter `lexi_memory_sheet.dart` | `test_lexi_memory.py`, `test_lexi_memory_mongo.py`, `test_lexi_personalization.py` |
| AI-CHAT-07 | Gợi ý câu trả lời | Groq sinh 2-3 câu trả lời mẫu khi Lexi kết thúc bằng câu hỏi | L | Hoàn thiện 85% | `POST /lexi/suggest-replies` | `services/lexi_reply_suggestions.py:58` | `test_lexi_reply_suggestions.py` |
| AI-CHAT-08 | Thẻ trực quan (visual card) | Groq sinh khối ```chart/grammar/compare```, client vẽ tại chỗ (#1173) | L | Hoàn thiện 85% | `POST /lexi/visualize` | `services/lexi_visual_card.py:78`, Flutter `chat_rich_blocks.dart`, `chat_chart_block.dart` | `test_lexi_visual_card.py` |
| AI-CHAT-09 | Bài luyện gợi ý (suggested practice) | Câu hỏi truy hồi tiếng Anh từ khái niệm yếu, chip gửi lại nguyên văn | L | Hoàn thiện 90% | trong response `/lexi/chat|stream` | `lexi_chat_service.py:275` | `test_lexi_concept_labels.py` |
| AI-CHAT-10 | Thẻ người học (learner card) | Lấy hồ sơ từ backend (≤0,6 s), cache Redis, quy tắc tên Việt/Tây, gợi ý khoá học | L, S | Hoàn thiện 90% | invalidate: `POST /api/v1/internal/learner-card/invalidate` | `services/learner_card.py`, `routes/learner_card_cache.py` | `test_learner_card.py`, `test_learner_card_invalidate.py` |
| AI-CHAT-11 | Quota + giới hạn gói Free | 30 RPM / 500 RPD / 12k TPM mỗi user; Free 30 lượt Lexi/ngày (`LEXI_CHAT_FREE_DAILY_LIMIT`) | L | Một phần 70% | áp trên các route chat | `core/quota_guard.py:37-41`, `routes/lexi_chat.py:63-90`, `clients/entitlement_client.py` | `test_quota_guard.py`, `test_entitlement_client.py` |
| AI-CHAT-12 | Idempotency lượt chat | Khoá `X-Idempotency-Key`, lease Redis, replay response | L | Hoàn thiện 90% | header trên `/lexi/chat|stream` | `services/lexi_idempotency_store.py` | `test_lexi_redis_claims.py`, `test_lexi_session_debt.py` |
| AI-CHAT-13 | Tóm tắt phiên (recap) | Tóm tắt phiên trước để đưa vào prompt | L | Hoàn thiện 85% | nội bộ | `lexi_chat_service.py:214` | qua `test_lexi_personalization.py` |
| AI-CHAT-14 | Topic chat: catalogue truyện/chủ đề | Danh sách truyện, danh mục, chi tiết, warm cache (preloader + subgraph hot cache) | L | Hoàn thiện 90% | `GET /api/v1/topics/stories`, `/categories`, `/stories/{id}`, `POST /stories/warm` | `routes/topic_chat.py:125-248`, `services/story_service.py`, `topic_catalog_service.py`, `topic_preloader.py` | `test_topic_chat_routes.py`, `test_topic_features.py` |
| AI-CHAT-15 | Topic chat: phiên và tin nhắn | Tạo phiên theo chủ đề, gửi tin (thường / stream), lịch sử, gợi ý giáo dục (educational hints) | L | Hoàn thiện 85% | `POST /topics/topic-sessions`, `POST …/{id}/messages[/stream]`, `GET …/{id}[/messages[/paged|/metadata]]` | `routes/topic_chat.py:249-794`, `topic_chat_service.py`, `topic_prompt_builder.py`, `educational_hints_parser.py` | `test_topic_chat_service.py`, `test_topic_chat_scripted.py`, `test_topic_prompt_*.py`, `test_educational_hints_parser.py` |
| AI-CHAT-16 | Chat legacy `/api/v1/chat` | Phiên/tin nhắn chat cũ qua TRACE-CAG; Flutter `ChatRepository` vẫn gọi | L | Một phần 70% | `POST/DELETE /api/v1/chat/sessions`, `POST /chat/messages`, `GET /chat/sessions/{id}/messages[...]`, `GET /chat/sessions/user/{id}` | `routes/chat.py`, Flutter `features/chat/data/datasources/chat_api_data_source.dart:220` | `test_orchestrator_cold_start.py`, `test_paged_metadata_endpoints.py` |
| AI-CHAT-17 | Soạn chủ đề (admin) | Liệt kê/tạo topic, gợi ý meta, bản nháp do Groq viết | A | Hoàn thiện 80% | ai: `/api/v1/admin/topics`, `/topics/suggest-meta`, `/topics/draft`, `/topics/{id}`; backend: `/admin/ai-proxy/topics*` | `routes/admin.py`, `services/topic_draft_service.py`, backend `routes/admin_ai_proxy.py` | `test_admin_routes.py`, `test_admin_topic_authoring.py` |
| AI-CHAT-18 | Health của chat | Tình trạng Lexi và LLM topic | L/Op | Một phần 60% | `GET /lexi/health`, `GET /topics/llm/health` | `routes/lexi_chat.py:748`, `routes/topic_chat.py:795-820` | một phần |

#### 1.2 AI-TCAG — Pipeline TRACE-CAG

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| AI-TCAG-01 | Orchestrator + vòng đời | Mở Kuzu, compile LangGraph, warm retrieval/GLiNER ở nền (giới hạn 45 s lúc khởi động) | S | Hoàn thiện 90% | `/health` (readiness KG) | `services/orchestrator.py`, `main.py:385-396` | `test_orchestrator_cold_start.py`, `trace_cag/test_system_tracecag.py` |
| AI-TCAG-02 | `input_node` | Nạp profile/history/epoch learner-state trong ngân sách Redis | S | Hoàn thiện 90% | nội bộ | `trace_cag/nodes_v2.py` | `trace_cag/test_input_node_io.py` |
| AI-TCAG-03 | Cache L0 (response) | Khoá HMAC user + câu hỏi + level, chứng chỉ phụ thuộc | S | Một phần 50% | nội bộ | `trace_cag/cache_utils.py` (1.737 dòng) | `test_cache_*.py` (~10 file) |
| AI-TCAG-04 | Cache L1 SCAR (reuse/patch/full) | Quyết định tái dùng theo rủi ro trạng thái | S | Shadow/Flag OFF 80% | nội bộ | `trace_cag/l1_state_cache.py`, `config.py:117` | `test_l1_*.py`, `test_scar_parity.py`, `test_patch_contract.py` |
| AI-TCAG-05 | Mở rộng KG (Kuzu) | Seed concept → best-first PedWeight 2 hop, cache Redis `kg:subgraph:v3:` theo phiên bản KG | S | Hoàn thiện 85% | nội bộ | `services/kg_service_v3.py`, `trace_cag/kg_utils.py` | `test_kg_*.py` (~8 file), `test_production_kg_isolation.py` |
| AI-TCAG-06 | Chẩn đoán lỗi (diagnosis) | Groq qwen 400 token, JSON lỗi/intent/root cause; fallback regex; `KG_DIAGNOSIS_BRIDGE` | S | Hoàn thiện 80% | nội bộ | `nodes_v2.py:735-985` | `test_diagnose_node.py`, `test_diagnosis_bridge.py`, `test_intent_inference.py` |
| AI-TCAG-07 | JIT mini-graph (GLiNER) | Trích thực thể từ câu hỏi bằng GLiNER small, LRU cache | S | Hoàn thiện 75% | nội bộ | `services/jit_graph_service.py:340` | `test_bounded_memory.py`, 7 file nhắc tới |
| AI-TCAG-08 | Truy hồi lai (hybrid retrieval) | Graph-local + dense MiniLM (NumPy) + tài liệu ngoài/Tavily + fusion + online pairwise ranker + `cefr_level_boost` | S | Hoàn thiện 80% | nội bộ | `trace_cag/retrieve.py`, `retrieval_service_v3.py`, `retrieval_ranker.py`, `document_intelligence.py`, `graph_analytics.py` | `test_retrieve_*.py`, `test_topic_routing.py`, `test_kg_query_ranking.py` |
| AI-TCAG-09 | Learner overlay | Mastery/forgetting (FSRS `1-R(t)`) để xếp lại ứng viên, batch-get 60 id | S | Shadow/Flag OFF trong code  | nội bộ → backend `/internal/learner-state` | `services/learner_overlay.py`, `clients/learner_state_client.py` | `test_learner_overlay.py`, `trace_cag/test_learner_kg.py`, `test_learner_state_overlay_integration.py` |
| AI-TCAG-10 | Thẻ khái niệm (concept cards) | Thẻ dùng chung theo (concept, level, band); bộ ánh xạ câu hỏi bằng embedding | S, Op | Shadow  85% | nội bộ; Mongo `tracecag_concept_cards` | `trace_cag/concept_cards.py`, `scripts/build_concept_cards.py`, `calibrate_question_mapper.py`, `eval_concept_cards.py` | `test_concept_cards.py`, `test_question_mapper.py`, `test_build_concept_cards.py`, `test_eval_concept_cards.py` |
| AI-TCAG-11 | Sinh câu trả lời (generate) | Persona + history + ngữ cảnh có nguồn → Groq; race Gemini khi có key; Ollama; câu dự phòng an toàn | S | Hoàn thiện 85% | nội bộ | `trace_cag/generate.py:466-1082` | `test_generate_*.py`, `test_cloud_first_routing.py`, `test_qwen_reasoning_override.py` |
| AI-TCAG-12 | Nhánh gợi ý tiếng mẹ đẻ / hỏi lại | Gợi ý tiếng Việt cho A1/A2 có lỗi; hỏi lại khi confidence < 0,5 | S | Hoàn thiện 80% | nội bộ | `nodes_v2.py:1230-1345`, `trace_cag/edges.py` | `test_native_language_hint.py`, `test_edges_routing.py`, `test_explanation_language.py` |
| AI-TCAG-13 | Action plan (bài tập kèm theo) | `ContentAutoGenerator` chọn mẫu bài tập **ngẫu nhiên** từ template cứng | S | Stub 30% | trong state `action_plan` | `generate.py:1021-1058`, `services/cag_service.py` (686 dòng) | 1 test gián tiếp |
| AI-TCAG-14 | Evaluation agent | Điểm CEFR/overall/text/retrieval mỗi lượt | S | Hoàn thiện 75% | nội bộ | `trace_cag/evaluation_agent.py` | `test_evaluation_agent.py` |
| AI-TCAG-15 | Turn metrics | Số đo không chứa văn bản: ttft, first_chunk, card_*, overlay_* | Op | Hoàn thiện 90% | `/api/v1/ai/monitoring/chat` | `trace_cag/turn_metrics.py`, `scripts/report_learner_overlay_metrics.py` | `test_turn_metrics.py`, `test_lexi_stream_metrics.py` |
| AI-TCAG-16 | Invalidation + chứng chỉ phụ thuộc | Vô hiệu ngược khi KG/learner thay đổi | S | Hoàn thiện 80% | nội bộ | `trace_cag/invalidation.py`, `dependencies.py` | `test_reverse_invalidation.py`, `test_cache_certificate_dependencies.py`, `test_dependency_trace.py` |
| AI-TCAG-17 | Cạnh tiền đề do admin duyệt | Kéo `prerequisite_of` từ backend mỗi 300 s và trộn vào KG | A, S | Hoàn thiện 85% | backend `GET /internal/kg/prerequisite-edges` | `services/kg_approved_prerequisites.py`, backend `routes/internal_kg.py`, `admin_kg_prerequisites.py` | `test_kg_approved_prerequisites.py` |
| AI-TCAG-18 | API KG nội bộ | Concept, cạnh tiền đề theo file, danh sách concept có thẻ | S | Hoàn thiện 90% | `GET /api/v1/internal/kg/concepts|file-prerequisites|card-concepts` | `routes/kg_internal.py` | 1 test |
| AI-TCAG-19 | Phân tích TRACE-CAG công khai | Gọi thẳng pipeline bằng JWT người học | L | Một phần 50% | `POST /api/v1/ai/trace-cag/analyze`, `GET /ai/trace-cag/health` | `routes/ai.py:52-130` | `test_e2e_ai_service.py` |
| AI-TCAG-20 | API tích hợp ngoài | Endpoint riêng tư, token băm | S | Flag OFF , không có route gateway | `POST /api/v1/integrations/trace-cag/v1/analyze` | `routes/integration_trace_cag.py`, `core/integration_service_auth.py:22` | `test_integration_trace_cag.py`, `tests/service/*` |
| AI-TCAG-21 | Nhánh benchmark (IRCoT, QA) | Phục vụ nghiên cứu, cùng graph | Op | Hoàn thiện cho nghiên cứu, không phục vụ người dùng | nội bộ | `trace_cag/benchmark/*` (~3.000 dòng trong gói prod) | `tests/benchmark/*` (13 file) |
| AI-TCAG-22 | Local llama KV | Sinh câu trả lời bằng llama-cpp tại chỗ | — | Code chết  nhưng wheel vẫn nằm trong image | — | `services/llama_kv_service.py` (345 dòng), `generate.py:827-841` | 1 test |

#### 1.3 AI-VOICE — STT, TTS, voice song công, phát âm

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| AI-VOICE-01 | STT streaming | WebSocket PCM16; Moonshine tiny streaming là chính, Sherpa zipformer dự phòng, Silero VAD, Whisper `small` int8 kiểm lại khi confidence thấp | L | Hoàn thiện 80% | `WS /api/v1/stt/stream` | `routes/stt.py:77`, `services/stt/*` (22 file) | `tests/stt/*` (21 file) |
| AI-VOICE-02 | STT tải tệp | Upload ≤10 MB → Whisper | L, S | Hoàn thiện 85% | `POST /api/v1/stt/transcribe` (backend podcasts gọi) | `routes/stt.py:418`, `services/stt_service.py` | `tests/stt/test_stt_routes.py` |
| AI-VOICE-03 | Chấm phát âm | Whisper `tiny.en` → so khớp chuỗi (SequenceMatcher), lọc từ tục | L (qua backend vocabulary) | Một phần 55% | `POST /api/v1/stt/assess-pronunciation` | `routes/pronunciation.py:43-125`, `short_clip_stt.py` | `test_pronunciation_routes.py` |
| AI-VOICE-04 | TTS | Piper `en_US-lessac-medium` (ONNX, 4 luồng), gTTS dự phòng | L, S | Hoàn thiện 85% | `POST /api/v1/tts/synthesize` | `routes/tts.py:98-207`, `services/tts_service.py`, Flutter `voice_remote_datasource.dart:86` | `test_tts_routes.py`, `test_piper_voice_resolution.py`, `test_gateway_setup_piper.py` |
| AI-VOICE-05 | TTS trong Lexi | Mỗi lượt Lexi sinh MP3 base64 bằng **gTTS** (không phải Piper) | L | Một phần 60% | trong response `/lexi/chat|stream` | `lexi_pipeline_helpers.py:139-218`, `lexi_chat_service.py:828,1347` | gián tiếp |
| AI-VOICE-06 | Voice song công (duplex) | Ticket ngắn hạn → WS phiên giọng nói, lượt nói qua TRACE-CAG, TTS stream | L | Flag OFF 75% | `GET /api/v1/voice/ready`, `POST /voice/ticket`, `WS /voice/stream` | `routes/voice.py`, `stt/duplex_turn.py`, `stt/voice_session.py`, `stt/streaming_tts.py`, Flutter `core/voice/duplex_voice_client.dart`, `duplex_voice_panel.dart` | `test_duplex_turn.py`, `test_voice_session.py`, `test_voice_ticket.py` |
| AI-VOICE-07 | Nhập giọng nói cho Lexi | `input_type=voice`: base64 → Whisper qua handler tương thích | L | Hoàn thiện 75% | trong `/lexi/chat` | `lexi_pipeline_helpers.py:221`, `handlers/whisper_handler.py` | không có test riêng cho handler |
| AI-VOICE-08 | Màn luyện nói (Flutter) | Nhận dạng trên máy/Web Speech, nút nói, thẻ điểm phát âm | L | Hoàn thiện 80% | client | `features/voice/presentation/screens/voice_practice_screen.dart`, `web_speech_recognition.dart` | test Flutter (không kiểm trong phạm vi này) |

#### 1.4 AI-GRADE — Chấm điểm và đánh giá nội dung

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| AI-GRADE-01 | Chấm bài viết trong bài học | Rubric CEFR 4 tiêu chí có trích dẫn; cổng `not_english`; `lesson-grader-v2` | S | Shadow/Feedback 80% | `POST /api/v1/internal/lesson-grade` | `services/lesson_grader.py`, backend `services/lesson_productive_grading.py` | `test_lesson_grader.py`, `test_lesson_grading_routes.py` |
| AI-GRADE-02 | Chấm đọc to | `100 × (1 − WER)` của bản ghi Whisper `tiny.en` so với câu mẫu | S | Shadow/Feedback 70% | như trên | `lesson_grader.py:300-345` | như trên, `test_benchmark_speaking_grader.py` |
| AI-GRADE-03 | Phản hồi cho người học (#1200) | Backend trả dải "strong/partly/focus" + lời của chính người học, không trả điểm | L | Hoàn thiện 80% | backend `GET /learning/attempts/{id}/feedback` | backend `routes/learning.py`, Flutter `productive_feedback_card.dart` | backend `test_productive_feedback.py` |
| AI-GRADE-04 | Chấm IELTS Writing/Speaking | 4 band descriptor mỗi kỹ năng, Groq JSON | L (qua backend) | Hoàn thiện 75% | `POST /api/v1/internal/ielts/grade` | `services/ielts_grader.py`, backend `routes/ielts.py` | `test_ielts_grader.py` |
| AI-GRADE-05 | Chẩn đoán lỗi độc lập | Dùng lại diagnosis của TRACE-CAG cho câu trả lời bài tập | S | Hoàn thiện 80% | `POST /api/v1/internal/diagnose` | `routes/error_diagnosis.py`, backend `services/exercise_evidence.py` | `test_error_diagnosis_routes.py`, `test_record_learner_errors.py` |
| AI-GRADE-06 | Content lint | Luật viết item (`item-rules-v3`) cho bài tập ngoài service, chỉ trả số đếm | S | Hoàn thiện 90% | `POST /api/v1/internal/content-lint` | `routes/content_lint.py`, `content_agent/item_rules.py` | `test_content_lint_route.py`, `test_content_item_rules.py` |
| AI-GRADE-07 | Hồ sơ CEFR của tập từ | Phân bố theo cấp (CEFR-J giữ trong ai-service), nhóm tối thiểu 10 từ | S | Hoàn thiện 90% | `POST /api/v1/internal/cefr-profile` | `routes/cefr_level_profile.py`, `services/cefr_lexicon.py` | `test_cefr_level_profile_route.py` |
| AI-GRADE-08 | Đặc trưng bài viết + benchmark | 9 đặc trưng lexicon (rho 0,55–0,58), benchmark ELLIPSE/speechocean762 | Op | Hoàn thiện cho nghiên cứu | script | `writing_features.py`, `grader_benchmark.py`, `scripts/benchmark_*_grader.py`, `fit_writing_features.py` | `test_writing_features.py`, `test_grader_benchmark.py` |

#### 1.5 AI-REC — Gợi ý học tập

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| AI-REC-01 | Xếp hạng gợi ý (RecGraph) | LangGraph: cache gate (Redis 300 s) → embed MiniLM → điểm tuyến tính `scoring_v2` → MMR + giữ slot từ đến hạn → giải thích theo mẫu | S | Hoàn thiện 80% | `POST /api/v1/internal/recommendations/rank` | `routes/recommendations.py`, `services/rec_graph/*` | `test_rec_graph_ranking.py`, `test_rec_graph_reasons.py` |
| AI-REC-02 | Cache vector ứng viên | 4.096 mục, khoá encode tuần tự sau restart | S | Hoàn thiện 90% | nội bộ | `rec_graph/nodes.py:123`, `embedding_service_v3.py` | `test_memory_governance.py` |
| AI-REC-03 | API gợi ý cho người học | Backend lọc CEFR/quota, gọi rank, ghi impression/feedback (`ProductEvent`, `VocabularyFeedback`, có `position`) | L | Hoàn thiện 85% | backend `GET /recommendations`, `GET /recommendations/learning-path`, `POST /recommendations/feedback` | backend `routes/recommendations.py`, `services/recommendation_client.py` | backend tests (ngoài phạm vi) |
| AI-REC-04 | Khối gợi ý trên Flutter | Section + store, theo dõi feedback | L | Hoàn thiện 85% | client | `features/recommendations/recommendation_section.dart`, `recommendation_store.dart` | Flutter tests |

#### 1.6 AI-AGENT — Agent và luồng dữ liệu nền

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| AI-AGENT-01 | Content agent | Kế hoạch giáo trình theo `declared_cefr`, enrich OEWN/CMUdict, sinh bài tập Groq → Gemini → template, kiểm mù `blind-answer-v2`, tạo nháp | A, S | Hoàn thiện 80% | ai: `/api/v1/internal/content-agent/jobs/{id}/records|generate|snapshots`, `/suggest-words`, `/sources`, `DELETE /jobs/{id}`; backend: `/admin/content-agent/*` (11 route) | `services/content_agent/*` (13 file), backend `routes/content_agent.py`, `content_agent_apply.py` | `test_content_agent_*.py` (8 file), `integration/test_licensed_etl_content_agent_flow.py` |
| AI-AGENT-02 | Notification agent | LangGraph: phân tích đối tượng → sinh biến thể → tự chấm → lặp tối đa 2 lần → chốt | A (qua Celery) | Hoàn thiện 75% | `POST /api/notification-agent/generate-content` | `services/notification_agent/*`, backend `tasks/notification_campaign.py:177` | `test_notification_agent_routes.py` |
| AI-AGENT-03 | Ranking agent insights | Groq viết nhận xét cho bản xem trước job XP/achievement | A | Hoàn thiện 70% | `POST /api/v1/internal/ranking-agent/insights`; backend `/admin/ranking-agent/jobs*` | `services/ranking_agent_insights.py`, backend `routes/ranking_agent.py`, `services/ranking_agent_ai_client.py` | `test_ranking_agent_routes.py` (không có unit test cho service) |
| AI-AGENT-04 | Spool observation người học | Mongo spool theo lease, 3 loại lỗi (park / dead / backoff), TTL chỉ cho delivered/dead | S | Hoàn thiện 90% | → backend `/api/v1/internal/learner-state/*` | `services/learner_observation_spool.py` (792 dòng) | `test_learner_observation_spool.py`, `test_observation_spool_golden.py`, `test_observation_spool_diagnosed_only.py` |
| AI-AGENT-05 | Audit AI | Phát sự kiện audit sang backend, có quality summary | S, A | Hoàn thiện 85% | backend `POST /ai-audit/events`, `GET /ai-audit/quality-summary` | `core/audit_emitter.py`, backend `routes/ai_audit.py` | `test_audit_emitter.py` |
| AI-AGENT-06 | Báo lỗi vận hành | Gom lỗi ai-service gửi trang lỗi admin | Op | Hoàn thiện 90% | nội bộ | `services/ops_error_reporter.py` | `test_ops_error_reporter.py` |

#### 1.7 AI-TRANS — Dịch và tiện ích, content ETL

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| AI-TRANS-01 | Dịch từ theo ngữ cảnh | Groq qwen 80 token → Ollama (thường không có) → rỗng | S (backend youtube) | Hoàn thiện 80% | `GET /api/v1/ai/translate` (admin key) | `routes/translate.py`, backend `ai_service_client.py:300` | `test_translate_routes.py` |
| AI-TRANS-02 | Content ETL (corpus từ vựng) | OEWN, CMUdict, CEFR-J… có pin sha256, snapshot bất biến, staleness watch | Op | Flag OFF lúc chạy ; CLI hoạt động 85% | CLI `python -m api.services.content_etl.cli sync` | `services/content_etl/*` | `tests/content_etl/*` (11 file), `test_reference_enrichment_flow.py` |
| AI-TRANS-03 | Nhật ký tương tác AI | Ghi/đọc `ai_interactions` (TTL 90 ngày), feedback, thống kê lỗi theo user | L | Code chết với client: Flutter/backend/admin không gọi | `POST /api/v1/ai/interactions`, `GET /ai/interactions/user/{id}`, `/session/{id}`, `POST /ai/interactions/{id}/feedback`, `GET /ai/analytics/user/{id}/errors` | `routes/ai.py:364-543`, `models/ai_repository.py` | không có test riêng |
| AI-TRANS-04 | Router thử Ollama | health/chat/analyze/models | Op | Flag OFF / gần như chết | `/api/v1/ollama/*` | `routes/ollama_router.py`, `services/ollama_service.py` | `test_ollama_router.py` |
| AI-TRANS-05 | Client chat backend → ai | `AIServiceClient.chat` gọi `/chat/respond` | — | Code chết: route không tồn tại ở ai-service, không có nơi gọi | — | backend `clients/ai_service_client.py:275-297` | — |

#### 1.8 AI-OPS — Vận hành ai-service

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| AI-OPS-01 | Lifespan có bảo vệ | Chỉ Mongo được phép làm chết process; mọi subsystem tuỳ chọn đều bọc try | Op | Hoàn thiện 95% | — | `main.py:260-490` | `test_main_lifespan.py` |
| AI-OPS-02 | ModelGateway | Ngân sách model (`MAX_MEMORY_MB` 1536) tách khỏi giới hạn process (85% cgroup), một MiniLM mỗi process | Op | Hoàn thiện 90% | — | `services/model_gateway.py`, `gateway_setup.py` | 11 file test nhắc tới, `test_memory_governance.py` |
| AI-OPS-03 | Groq key pool | Điều phối key và giới hạn RPM/TPM qua Redis, lease cho voice | Op | Hoàn thiện 85% | — | `core/groq_key_pool.py` | `test_groq_key_pool.py`, `test_resolve_groq_model.py` |
| AI-OPS-04 | Điều tiết LLM | `_throttled_post_json`, retry/cooldown, `reasoning_effort:none` cho qwen | Op | Hoàn thiện 85% | — | `trace_cag/llm_client.py`, `provider_state.py` | `test_llm_client.py`, `test_llm_client_pacing.py` |
| AI-OPS-05 | Rate limit + quota | Rate limit IP (nginx) + quota user (Redis) | Op | Hoàn thiện 85% | — | `core/rate_limiter.py`, `quota_guard.py`, `gateway/nginx/templates/default.conf.template:406-490` | `test_rate_limiter.py`, `test_quota_guard.py` |
| AI-OPS-06 | Endpoint giám sát | chat metrics, spool, llm-keys, dashboard, metric theo tên, system, health | A (qua backend proxy) | Hoàn thiện 85% | `GET /api/v1/ai/monitoring/*`; backend `/admin/ai-proxy/monitoring/*` | `routes/ai.py:173-362`, `ai_monitoring.py`, `performance_monitor.py` | `test_ai_monitoring.py`, `test_monitoring_security.py` |
| AI-OPS-07 | Health / live / warmup | `/health` = KG sẵn sàng; `/live` hằng thời gian; `/warmup` preload ở nền | Op | Một phần 70% | `/health`, `/live`, `/warmup`, `/api/v1/warmup`, `/api/v1/ai/warmup` | `main.py:606-656`, `routes/ai.py:133-160` | `test_metrics_endpoint.py` |
| AI-OPS-08 | Metrics Prometheus | Instrumentator + telemetry production | Op | Hoàn thiện 85% | `/metrics` | `core/metrics.py`, `services/{metrics,telemetry,production_telemetry,performance_monitor,ai_monitoring}.py` | `test_metrics_endpoint.py`, `test_production_telemetry.py` |
| AI-OPS-09 | Xác thực | JWT dùng chung secret backend, kiểm token thu hồi trên Redis, admin key, internal key, token content agent | Op | Hoàn thiện 90% | — | `core/auth.py`, `auth_revocation.py`, `routes/admin.py` | `test_auth_module.py`, `test_auth_revocation.py` |

**Tổng số mã:** 80 chức năng (CHAT 18, TCAG 22, VOICE 8, GRADE 8, REC 4, AGENT 6, TRANS 5, OPS 9).

---

### 2. Kiến trúc pipeline AI

#### 2.1 Sơ đồ tổng thể

```text
Flutter (lexi_chat / chat / voice / recommendations)
   │ HTTPS (Cloudflare → edge nginx → gateway nginx; /api/v1/internal/* bị chặn 404 ở gateway)
   ▼
ai-service (FastAPI, uvicorn --workers 1, container 2 vCPU / 2 GB)
 ├─ /api/v1/lexi/{chat,stream}   ─┐
 ├─ /api/v1/topics/...           ─┤  quota Redis + Free cap (chỉ Lexi) + idempotency
 ├─ /api/v1/chat/messages        ─┘
 │        │  song song: learner card (backend ≤0,6 s) │ recap (Mongo) │ memory (Mongo) │ STT nếu voice
 │        ▼
 │   TRACE-CAG (LangGraph StateGraph)
 │     input_node ─▶ cache_gate (L0 exact; L1 SCAR = off) ──hit──▶ END
 │                         │ miss
 │                         ▼
 │     kg_diagnose_node (song song)
 │        ├─ KG expand: Kuzu best-first 2 hop (cache Redis kg:subgraph:v3, TTL 7 ngày)
 │        ├─ Diagnosis: Groq qwen3.8-27b, 400 token, JSON  → fallback regex
 │        └─ JIT mini-graph: GLiNER small (CPU)            → fallback regex
 │        ▼ (+ learner overlay: batch-get 60 concept từ backend, FSRS 1-R(t))
 │     route: confidence<0.5 → clarify │ A1/A2 có lỗi → native hint (Groq 200 token) │ còn lại
 │        ▼
 │     retrieve_node: graph-local + dense MiniLM (NumPy RAM, ~15k concept) + external docs/Tavily (tuỳ key)
 │                    + fusion + online pairwise ranker (RAM, mất khi restart) + cefr_level_boost
 │                    → concept card lookup (shadow; Mongo, 50 ms) dùng lại query vector
 │        ▼
 │     generate_node: prompt persona + history + "Reference material" + web_reference (user role)
 │                    Groq (stream hoặc race với Gemini nếu có key) → Ollama → câu an toàn
 │                    + action_plan (template ngẫu nhiên) + ghi L0
 │        ▼
 │   hậu xử lý: sanitize → gTTS (≤8 s, chặn sự kiện done) → Mongo lexi_messages → memory facts
 │              → learner observation spool (Mongo) ──▶ backend /internal/learner-state
 │              → turn metrics (Mongo tracecag_turn_metrics) → audit → backend /ai-audit/events
 │
 ├─ Voice: WS /stt/stream (Moonshine → Sherpa, Silero VAD, Whisper small verify) │ /tts (Piper → gTTS)
 │         /voice/* duplex (OFF) │ /stt/assess-pronunciation (Whisper tiny.en + so chuỗi)
 └─ Internal (chỉ backend gọi, qua mạng docker):
      lesson-grade │ ielts/grade │ diagnose │ content-lint │ cefr-profile │ recommendations/rank
      content-agent │ ranking-agent │ learner-card/invalidate │ kg/* │ notification-agent

Lưu trữ: Kuzu (topology KG, khoá file → 1 process) │ Redis (cache, quota, key pool) │ Mongo (chat, spool, cards, metrics)
         │ Postgres qua backend (learner state bền vững) │ NumPy RAM (embedding) │ data/cache (vector đã encode)
```

#### 2.2 Model nào dùng ở đâu

| Model | Loại | Nơi dùng | Chạy ở |
|---|---|---|---|
| `qwen/qwen3.8-27b` (Groq, `reasoning_effort:none` cho chat) | LLM | Generate, diagnosis, native hint, suggest-replies, visual card, translate, IELTS, lesson grader (viết), notification agent, ranking insights, topic draft, content agent (bật reasoning) | Groq cloud |
| `gemini-2.0-flash` / `gemini-2.5-flash` / `gemini-1.5-flash` | LLM dự phòng | Race trong generate (`generate.py:612,912`), content agent (`generator.py:769`), gateway handler (`gateway_setup.py:213`) | Google cloud |
| Ollama `lexilingo-qwen3-1.7b` | LLM local | Fallback generate, translate, diagnosis qua gateway | Không deploy (`OLLAMA_ENABLED=false`) |
| llama-cpp GGUF | LLM local | `llama_kv_service` | Tắt; wheel vẫn được build vào image |
| `all-MiniLM-L6-v2` | Embedding 384-d | Dense retrieval, question mapper của concept card, RecGraph, vector cache | CPU, một bản mỗi process |
| GLiNER small | NER zero-shot | JIT mini-graph mỗi lượt cache-miss | CPU, nạp lười |
| Moonshine tiny streaming | STT streaming | WS `/stt/stream` | CPU |
| Sherpa-ONNX zipformer + Silero VAD | STT dự phòng + VAD | WS `/stt/stream` | CPU |
| faster-whisper `small` int8 | STT kiểm lại | verify khi confidence < 0,85; `/stt/transcribe`; voice input Lexi | CPU, tối đa 2 song song |
| faster-whisper `tiny.en` | STT ngắn | Chấm phát âm, chấm đọc to | CPU, khoá toàn cục 1 lượt (`short_clip_stt.py:27`) |
| Piper `en_US-lessac-medium` | TTS | `/tts/synthesize`, duplex | CPU ONNX, 4 luồng |
| gTTS | TTS | **Mọi lượt Lexi có `enable_tts`** và dự phòng của `/tts` | Mạng ngoài |
| torch + transformers + peft + accelerate | Hạ tầng | Kéo theo bởi sentence-transformers/GLiNER; `peft` không thấy dùng trong runtime | CPU |

## Phần D — Nội dung, Pipeline nội dung, Quản trị, MCP, Tích hợp (CNT · CAG · ADM · MCP · INT)

### 1. Bảng chức năng

#### 1.1 CNT — Bề mặt tiêu thụ nội dung (News, Sách, Podcast, YouTube, quiz nội dung, thời gian & XP nội dung)

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| CNT-01 | Danh sách tin tức | Tin theo chuyên mục / CEFR / tìm kiếm, phân trang; nguồn NewsAPI + newsdata.io qua `quota_manager` + cache 2 tầng (Redis/DB) | Learner (ẩn danh được) | Hoàn thiện 90% | `GET /news`, `GET /news/categories` | `BE/routes/news.py:73,205`, `FL/features/news/data/repositories/news_repository.dart`, `.../providers/news_provider.dart`, `.../screens/news_list_screen.dart` | `tests/test_news_routes.py`; `news_entities_test`, `news_provider_requests_test` |
| CNT-02 | Đọc toàn văn bài báo | Scrape bài gốc bằng trafilatura (NewsAPI free cắt 200 ký tự), chặn SSRF + DNS rebinding (`safe_http`), cache 24h Redis / 7 ngày DB, rate-limit 30/phút/IP | Learner (ẩn danh) | Hoàn thiện kỹ thuật 85% | `POST /news/full-content` | `BE/routes/news.py:215-330`, `BE/core/middleware.py:62` | `test_news_routes.py`; `news_detail_read_original_test` |
| CNT-03 | Proxy ảnh tin | Proxy ảnh để vượt CORS trên web, chỉ URL công khai | Learner (ẩn danh) | Hoàn thiện 90% | `GET /news/proxy/image` | `BE/routes/news.py:170` | `test_news_routes.py` |
| CNT-04 | Quiz đọc hiểu tin | 5 câu sinh **bằng template** từ câu đầu bài (không LLM), niêm phong đáp án (`seal_quiz`, trộn đáp án theo key), cache key gồm fingerprint text client gửi | Learner | Một phần 55% | `GET /news/{article_id}/quiz` | `BE/routes/news.py:408-460,704-960`, `BE/services/content_quiz.py`, `FL/.../news_quiz_screen.dart` | `test_news_routes.py`, `test_content_quiz.py`; `news_quiz_screen_test`, `news_provider_grading_test` |
| CNT-05 | Chấm quiz nội dung (News/Book) | Chấm trên server, câu đầu tiên trả lời là chốt, trả XP theo tỉ lệ đúng, chia chung **content budget** (4/15', 16/60'), ghi evidence kỹ năng | Learner (đăng nhập) | Hoàn thiện 85% | `POST /content-quiz/answer`, `POST /content-quiz/complete` | `BE/routes/content_quiz.py`, `BE/services/content_xp_policy.py` | `test_content_quiz.py`, `test_content_xp_policy.py`, `test_no_answer_keys_in_learner_responses.py` |
| CNT-06 | Thư viện sách | Gợi ý theo cấp (hard-code curated), tìm kiếm & duyệt qua Gutendex/OpenLibrary | Learner (ẩn danh) | Hoàn thiện 85% | `GET /books/recommended`, `/books/search`, `/books/browse` | `BE/routes/books.py:815-975`, `FL/features/books/data/repositories/book_repository.dart`, `book_library_screen.dart`, `book_detail_screen.dart` | `test_books_routes.py`; `book_library_screen_test`, `book_detail_screen_test` |
| CNT-07 | Proxy văn bản/ảnh sách | Proxy có allowlist domain (gutenberg, pglaf mirror, gutendex, openlibrary) | Learner (ẩn danh) | Hoàn thiện 90% | `GET /books/proxy/text`, `/books/proxy/image` | `BE/routes/books.py:651-810` | `test_books_routes.py` (3 file chạm `books/proxy`) |
| CNT-08 | Trình đọc sách | Phân trang theo layout, typography, bookmark, lưu vị trí, "tiếp tục đọc", lưu sách, tải offline; dữ liệu device-only theo `UserScopeService.scopedKey` | Learner | Hoàn thiện 90% | (client) + XP qua `/xp/award` | `FL/features/books/presentation/providers/book_provider.dart` (1.162 dòng), `layout/book_paginator.dart`, `screens/book_reader_screen.dart` | 18 test Flutter (`book_paginator_test`, `book_provider_position_test`, `book_reader_screen_test`…) |
| CNT-09 | Quiz chương sách | Template theo chương (theme suy từ text, 1 từ vựng, distractor kiểu "The cover design and page layout") | Learner | Một phần 50% | `GET /books/{book_id}/quiz` (+ CNT-05) | `BE/routes/books.py:158-260,978` | `test_books_routes.py`; `book_quiz_screen_test`, `quiz_sections_test` |
| CNT-10 | Khám phá podcast | Curated (BBC Learning English, NPR, Business English Pod), tìm kiếm PodcastIndex, danh sách tập (RSS) | Learner (ẩn danh) | Hoàn thiện 85% | `GET /podcasts/curated`, `/podcasts/search`, `/podcasts/episodes`, `/podcasts/proxy/image` | `BE/routes/podcasts.py:50-470`, `FL/features/podcast/...podcast_repository.dart`, `podcast_explore_screen.dart` | `test_podcasts_routes.py`, `test_podcasts_proxy.py`; `podcast_explore_screen_test` |
| CNT-11 | Phát podcast | Giải redirect audio (302 tới CDN), audio_service nền, sleep timer, follow, tải tập, lịch sử nghe | Learner | Hoàn thiện 85% | `GET /podcasts/audio` | `BE/routes/podcasts.py:280-325`, `FL/.../podcast_player_screen.dart`, `audio_player_controls.dart`, `data/services/listening_history_recorder.dart` | `podcast_audio_handler_sleep_timer_test`, `podcast_audio_uri_test`, `listening_history_recorder_test` |
| CNT-12 | Transcript podcast | Tải ≤20 MB audio, Whisper qua ai-service, cache theo fingerprint | Learner (đăng nhập) | Hoàn thiện 75% | `POST /podcasts/transcript` | `BE/routes/podcasts.py:516+`, `FL/.../widgets/transcript_panel.dart` | `test_podcasts_routes.py`; `podcast_transcript_test` |
| CNT-13 | Khám phá YouTube | Kênh curated, discovery feed, tìm kiếm (YouTube Data API, pool kênh cấu hình được), video theo kênh | Learner (ẩn danh) | Hoàn thiện 85% | `GET /youtube/channels`, `/youtube/discovery`, `/youtube/search`, `/youtube/channels/{id}/videos` | `BE/routes/youtube.py:79-450`, `BE/services/youtube_upstream.py`, `FL/features/youtube/...` | `test_youtube_routes.py`, `test_youtube_pool.py`, `test_youtube_resilience.py`; `youtube_explore_screen_test`, `video_discovery_test` |
| CNT-14 | Phụ đề YouTube + chạm từ | Lấy caption, cache 7 ngày/1 năm; app tách từ để tra | Learner (ẩn danh) | Hoàn thiện kỹ thuật 80% | `GET /youtube/captions/{video_id}` | `BE/routes/youtube.py:227-340`, `FL/.../youtube_player_screen.dart` | `test_youtube_routes.py`; `captions_status_test`, `caption_words_test` |
| CNT-15 | Tra/dịch từ trong video | dictionaryapi.dev + LLM dịch theo ngữ cảnh (ai-service, Groq) | Learner (ẩn danh) | Một phần 65% | `GET /youtube/translate` | `BE/routes/youtube.py:452-530` | `test_youtube_routes.py`; `translation_session_test` |
| CNT-16 | Lưu video & lịch sử xem | Client-side, khóa theo user | Learner | Hoàn thiện 90% | (client) | `FL/.../youtube_provider.dart` (saveVideo, addToHistory…) | `youtube_provider_account_test` |
| CNT-17 | ContentTimeTracker | Đo thời gian đọc/xem/nghe, gửi chunk 5 phút idempotent (`read:<id>:<n>`, `<videoId>:<n>`, `ep:<sha1>:<n>`), idle 2', video tính theo position advance | Learner | Hoàn thiện 90% | `POST /xp/award` | `FL/core/services/content_time_tracker.dart` (dùng ở news_detail, book_reader, youtube_player, podcast_player) | `test/core/services/content_time_tracker_test.dart` |
| CNT-18 | Content XP policy | Server định giá chunk (5 XP), milestone sách 10/20, chặn tốc độ (CONTENT_BUDGET), 429 `content_budget` | Hệ thống | Hoàn thiện 90% | `POST /xp/award` | `BE/services/content_xp_policy.py`, `BE/routes/xp.py:109` | `test_content_xp_policy.py` |
| CNT-19 | Báo cáo hoạt động nội dung | Tab "Content" của Progress: phút/sự kiện theo nguồn | Learner | Hoàn thiện 90% | `GET /xp/content-activity` | `BE/routes/xp.py:266`, `FL/features/progress/data/models/content_activity_model.dart` | (có trong test xp/progress — chưa chắc tên file) |
| CNT-20 | Offline Sync Center | Xem/xóa cache hết hạn, xóa toàn bộ cache, snapshot hàng đợi sync | Learner | Hoàn thiện 75% | (client) | `FL/features/offline/presentation/pages/offline_sync_center_page.dart`, `FL/core/services/background_sync_queue_service.dart` | `offline_sync_snapshot_test`, `vocab_and_lexi_offline_smoke_test` |
| CNT-21 | Lỗi quiz → Sổ lỗi | Câu sai trong quiz news/book đưa vào mistake notebook | Learner | Hoàn thiện 80% | (qua mistakes API) | `news_provider.dart` `_recordSubmittedMistakes`, `book_provider.dart` `_saveQuizMistake` | `news_provider_mistakes_test` |

#### 1.2 CAG — Pipeline nội dung khóa học

| Mã | Tên chức năng | Mô tả ngắn | Actor | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| CAG-01 | Content Agent — nguồn & upload | Upload file nguồn (bắt buộc `rights_confirmed`), liệt kê snapshot nguồn (pin sha256) | Admin (`content_agent:*`) | Hoàn thiện 85% | `POST /admin/content-agent/uploads`, `GET .../sources` | `BE/routes/content_agent.py:100-235`, `BE/services/content_agent_uploads.py`, `content_agent_sources.py` | `test_content_agent_uploads.py`, `test_content_agent_upload_ingest.py`, `test_content_agent_sources.py` |
| CAG-02 | Content Agent — job sinh khóa | Gợi ý từ, tạo job (Groq qwen → Gemini → template), xem preview, sửa record, apply (tạo course→unit→lesson draft), retry, cancel | Admin | Hoàn thiện 85% | `POST .../suggest-words`, `POST/GET .../jobs`, `GET .../jobs/{id}`, `GET .../preview`, `PATCH .../records/{rid}`, `POST .../apply|retry|cancel` | `BE/routes/content_agent.py`, `BE/services/content_agent_apply.py`, `content_agent_jobs.py`, `AI/services/content_agent/{planner,generator,enrichment,verification,item_rules}.py`, `ADW/components/content-agent/ContentAgentDrawer.tsx` | `test_content_agent_{routes,jobs,records,apply,tasks,validation,contract}.py`; ai-service `test_content_agent_*` (7 file) |
| CAG-03 | Luật item & content-lint | `item_rules.py` (`item-rules-v3`) là "luật"; backend gọi `/internal/content-lint` (chỉ đếm, không gửi từ) | Hệ thống | Hoàn thiện 90% | `POST /api/v1/internal/content-lint` (ai-service) | `AI/services/content_agent/item_rules.py`, `AI/routes/content_lint.py` | `test_content_item_rules.py`, `test_content_lint_route.py` |
| CAG-04 | Blind second pass | Model trả lời mù lại câu hỏi choice/matching/arrange (`blind-answer-v1/v2`) | Hệ thống | Hoàn thiện 80% | (nội bộ) | `AI/services/content_agent/verification.py` | `test_content_agent_steps.py` (chưa chắc) |
| CAG-05 | Publish gate | `course_readiness`: playable, review từng lesson, AI evidence, can-do, licence nguồn, level fit, item quality; waiver ≥20 ký tự cho 3 check; ghi `CoursePublishRecord` | Admin | Hoàn thiện 90% | `GET /admin/courses/{id}/publish-readiness`, `PUT /admin/courses/{id}` | `BE/services/content_evidence.py` (`course_readiness`, `publish_if_ready`), `ADW/components/CoursePublishDialog.tsx` | `test_course_publish_gate.py`, `test_content_evidence.py` |
| CAG-06 | Duyệt lesson gắn hash | Approve/withdraw bound với hash nội dung; sửa = mất duyệt; phải acknowledge flag | Admin | Hoàn thiện 85% | `POST /admin/lessons/{id}/review`, `POST /admin/courses/{id}/lessons/review-bulk` | `BE/routes/admin_courses.py:731,1130` | `test_content_evidence.py`, `test_admin_routes.py` |
| CAG-07 | Provenance AI | Server tự dựng `content.provenance`, strip từ client | Hệ thống | Hoàn thiện 90% | (mọi write lesson) | `BE/services/content_evidence.py` (`stamp_new_content`, `merge_on_edit`) | `test_content_evidence.py`, `test_vocabulary_provenance.py` |
| CAG-08 | Tổng hợp evidence | Đếm lesson theo origin/review state | Admin | Một phần 50% | `GET /admin/content-evidence/summary` | `BE/routes/admin_content_evidence.py:13` | có 1 test chạm path |
| CAG-09 | Báo cáo chất lượng khóa | CEFR level-fit (ai-service `/internal/cefr-profile`) + cân bằng kỹ năng | Admin | Một phần 50% | `GET /admin/courses/{id}/quality` | `BE/routes/admin_course_quality.py`, `BE/services/cefr_level_fit.py` | `test_cefr_level_fit.py` |
| CAG-10 | KG prerequisites | Đề xuất/duyệt/từ chối/retire cạnh `prerequisite_of`; ai-service kéo cạnh đã duyệt | Admin / ai-service | Hoàn thiện 85% | `GET/POST /admin/kg/prerequisites`, `/file-edges`, `/concepts`, `/coverage`, `POST /{id}/approve|reject|retire`, `GET /internal/kg/prerequisite-edges` | `BE/routes/admin_kg_prerequisites.py`, `BE/routes/internal_kg.py`, `BE/services/kg_prerequisites.py`, `ADW/pages/KgPrerequisitesPage.tsx` | `test_kg_prerequisites.py`, `test_kg_prerequisites_migration.py`; `KgPrerequisitesPage.test.tsx` |
| CAG-11 | Sinh bài tập AI cho 1 lesson | Draft exercise qua Groq, không lưu vào khóa đã publish | Admin | Hoàn thiện 85% | `POST /admin/lessons/{id}/generate-exercises` | `BE/routes/admin_courses.py:1192` | `test_admin_generate_exercises.py` |
| CAG-12 | Import/Export khóa (JSON) | Export/import 15 khóa lớn ở `content/courses/*.json`; bulk import từ admin | Admin / Dev | Hoàn thiện 85% | `POST /admin/courses/bulk-import` | `scripts/export_course_content.py`, `scripts/import_course_content.py`, `BE/services/course_content_import.py`, `ADW/components/CourseImportModal.tsx` | `test_course_content_import.py`; `CourseImportModal.test.tsx` |
| CAG-13 | Open courses | Catalog khóa mở (MIT/LICENSE kèm), import thành draft | Admin | Hoàn thiện 80% | `GET /admin/courses/open/catalog`, `POST /admin/courses/open/{key}/import` | `BE/services/open_courses/`, `ADW/components/OpenCoursePicker.tsx`, `scripts/prepare_open_courses.py` | `test_open_courses.py` |
| CAG-14 | Practice import (TSV) | parse → check → import | Admin | Hoàn thiện 80% | `POST /admin/courses/practice/{parse,check,import}` | `BE/routes/admin_courses.py:631-720`, `ADW/lib/practiceApi.ts`, `ADW/components/PracticeImport.tsx` | `test_practice_import.py`; `PracticeImport.test.tsx` |
| CAG-15 | Trích text PDF | Cho admin dán nội dung import | Admin | Hoàn thiện 75% | `POST /admin/import/extract-pdf-text` | `BE/routes/admin_courses.py:1653` | 1 test chạm path |
| CAG-16 | Seed dữ liệu | `seed_courses_directly → seed_analytics → seed_demo_data → seed_questions`; `seed_guard.require_sandbox`; `POST /admin/seed` chỉ ở development (404 khác) | Dev / Super admin | Hoàn thiện 85% | `POST /admin/seed` | `scripts/seed_*.py`, `scripts/seed_guard.py`, `BE/services/admin_seed_service.py`, `BE/routes/admin_system.py:34-46` | `test_seed_integrity.py`, `test_seed_sandbox.py` |
| CAG-17 | generate_exercises_ai | Lấp lesson rỗng / `--regenerate` lesson yếu, chỉ ghi khi qua `sanitize_exercises` | Dev | Hoàn thiện 85% | (script) | `scripts/generate_exercises_ai.py` | `test_generate_exercises_persist.py`, `test_generate_exercises_sanitize.py` |
| CAG-18 | audit_course_content | Báo cáo/sửa lesson không chơi được, counter, matching, evidence | Dev | Hoàn thiện 90% | (script) | `scripts/audit_course_content.py` | `test_audit_course_repair.py` |
| CAG-19 | Reading lessons generator | Bài đọc từ passage mở đã pin (manifest) | Dev | Hoàn thiện 80% | (script) | `scripts/generate_reading_lessons.py`, `BE/services/reading_lessons.py`, `scripts/reading_passage_manifest.json` | `test_reading_lessons.py` |
| CAG-20 | IELTS paper generator | Đề Reading gốc từ passage pin (Wikipedia oldid, Gutenberg, .gov), qwen + blind pass, ≥40 câu sống sót, draft `is_published=false`; Listening **không** sinh | Dev | Một phần 70% | (script) + `/admin/ielts/*` | `scripts/generate_ielts_paper.py`, `BE/services/ielts_paper_builder.py`, `scripts/ielts_passage_manifest.json`, `scripts/audit_ielts_realism.py`, `attach_ielts_audio.py` | `test_generate_ielts_paper.py`, `test_ielts_provenance.py` |
| CAG-21 | Content ETL từ vựng | OEWN/CMUdict/CEFR-J…, bật khi pin ref+sha256; chỉ ra record từ vựng, không ra lesson | Dev / ai-service | Hoàn thiện 75% | CLI `python -m api.services.content_etl.cli` | `AI/services/content_etl/` | `ai-service/tests/content_etl/` |
| CAG-22 | Gắn nhãn skill / backfill | `backfill_content_skill.py`, `backfill_course_labels.py` | Dev | Hoàn thiện 75% | (script) | `scripts/backfill_content_skill.py` | (chưa thấy test riêng — chưa chắc) |
| CAG-23 | Reference content & vocab import gate | Import/export nội dung tham chiếu, gate import từ vựng | Dev / Admin | Hoàn thiện 75% | `POST /admin/vocabulary/bulk-import` | `BE/services/reference_content.py`, `BE/services/vocabulary_import_gate.py`, `scripts/import_reference_content.py` | `test_reference_content.py` |
| CAG-24 | Crawl RSS thành khóa | Crawl BBC/NYT/Guardian/NASA thành lesson đọc (publish gate giữ unpublished) | Dev | Gần Code chết | (script) | `scripts/seed_empty_tables_and_crawl.py:89-95` | `test_seed_sandbox.py` (chỉ guard) |
| CAG-25 | Script legacy/một lần | `fill_with_groq.py`, `import_json_to_db.py`, `debug_tags.py`, `check_db_data.py`, `check_import_status.py`, `check_lessons.py`, `inspect_all_courses.py`, `update_db_tags.py`, `tag_basic_words.py`, `restore_vietnamese_accents.py`, `seed_nhthang.py`, `scripts/test_*.py` | — | Code chết | — | `backend-service/scripts/` | không |

#### 1.3 ADM — Quản trị

##### 1.3.a Admin web (`admin-service`, React) — mỗi trang một dòng

Phân quyền phía UI chỉ ẩn menu (`App.tsx:69-97` lọc `can(permission)`); **backend là nơi enforce** (`require_resource` / `require_permission` / `get_current_super_admin` trong `BE/core/dependencies.py:228-320`, mọi admin đều phải có session Google: `_require_backend_session`).

| Mã | Trang / chức năng | Mô tả ngắn | Actor (quyền BE) | Mức hoàn thiện | API endpoint(s) | File chính | Test có sẵn |
|---|---|---|---|---|---|---|---|
| ADM-01 | Đăng nhập & điều hướng vai trò | Google Sign-In, refresh token HttpOnly cookie (khi cùng site); `/` chuyển theo role | Admin/Super | Hoàn thiện 90% | `POST /auth/google`, `/auth/refresh`, `/auth/logout`, `GET /auth/me` | `ADW/pages/LoginPage.tsx`, `RoleRedirectPage.tsx`, `components/AuthProvider.tsx`, `lib/auth.ts`, `lib/sessionTransport.ts` | `LoginPage.test.ts`, `AuthProvider.test.tsx`, `session.cookie.test.ts`, `api.refresh.test.ts` |
| ADM-02 | Dashboard admin | KPI, tăng trưởng user, engagement, khóa phổ biến, funnel hoàn thành, thống kê RBAC | `analytics:read`, `rbac:read` | Hoàn thiện 85% | `GET /admin/analytics/dashboard/{kpis,user-growth,engagement,course-popularity,completion-funnel}`, `GET /admin/rbac/dashboard` | `ADW/pages/EnhancedAdminDashboard.tsx`, `components/dashboard/*`, `BE/routes/analytics.py` | `EnhancedAdminDashboard.test.tsx`; `test_analytics.py` |
| ADM-03 | Quản lý người dùng | Lọc/tìm/sắp xếp, chi tiết, sửa, khóa/mở, đổi role (super), xóa vĩnh viễn (super), bulk action, activity | `users:read/update`, super | Hoàn thiện 90% | `GET/PUT /admin/users`, `/{id}`, `/{id}/status`, `/{id}/role`, `DELETE /{id}/permanent`, `POST /bulk-action`, `GET /{id}/activity` | `ADW/pages/UserManagementPage.tsx`, `components/user-management/*`, `BE/routes/user_management.py` | `UserManagementPage.test.tsx`, `UserDetailModal.test.tsx`; `test_admin_user_safety.py`, `test_admin_user_activity.py` |
| ADM-04 | Hỗ trợ người dùng (support panels) | Ví gem (xem; điều chỉnh = super), XP ledger, kho đồ, premium (cấp/thu = super), điểm productive grading của 1 learner | `users:read`, super | Hoàn thiện 85% | `GET /admin/users/{id}/{wallet,xp-transactions,inventory,entitlements,productive-grading}`, `POST .../wallet/adjust`, `POST .../entitlements/grant|revoke` | `components/user-management/UserWalletPanel.tsx`, `UserPremiumPanel.tsx`, `UserProductiveGradingPanel.tsx`, `BE/routes/admin_user_support.py` | `UserSupportPanels.test.tsx`; `test_admin_user_support.py` |
| ADM-05 | Tặng quà cho learner | Gem/khóa/avatar/item, giới hạn theo gem-limits của từng admin | `gifts:grant` | Hoàn thiện 85% | `POST /admin/users/{id}/gift` | `UserDetailModal.tsx`, `BE/routes/user_management.py:924` | `test_admin_gifting.py` |
| ADM-06 | Sổ cái gem | Lịch sử gem admin đã phát, hạn mức còn lại | `gifts:read` | Hoàn thiện 85% | `GET /admin/gem-grants`, `GET /admin/gem-limits` | `ADW/pages/GemLedgerPage.tsx`, `lib/gemLimitsApi.ts`, `BE/routes/admin_gem_ledger.py` | `GemLedgerPage.test.tsx`; `test_gem_limits.py` |
| ADM-07 | Khóa học | CRUD, ảnh bìa, publish dialog + readiness, import JSON, open course, practice import, Content Agent drawer | `courses:*` | Hoàn thiện 90% | `/admin/courses*`, `/admin/upload/course-image`, `/categories` | `ADW/pages/CoursesPage.tsx`, `CoursePublishDialog.tsx`, `CourseImportModal.tsx`, `OpenCoursePicker.tsx`, `BE/routes/admin_courses.py` | `CoursesPage.test.tsx`; `test_admin_routes.py`, `test_course_publish_gate.py` |
| ADM-08 | Units | CRUD unit trong khóa | `courses:*` | Hoàn thiện 90% | `GET/POST /admin/units`, `PUT/DELETE /admin/units/{id}` | `ADW/pages/UnitsPage.tsx` | `UnitsPage.test.tsx` |
| ADM-09 | Lessons | CRUD lesson, review hàng loạt | `courses:*` | Hoàn thiện 90% | `/admin/lessons*`, `review-bulk` | `ADW/pages/LessonsPage.tsx` | `LessonsPage.test.tsx` |
| ADM-10 | Soạn bài tập lesson | Form theo loại exercise (contract `exercise-types-v1.json`), evidence panel, sinh bài AI, duyệt | `courses:*` | Hoàn thiện 90% | `GET /admin/lessons/{id}`, `PUT .../content`, `POST .../review`, `POST .../generate-exercises` | `ADW/pages/LessonExercisesPage.tsx`, `components/ExerciseTypeForm.tsx`, `LessonEvidencePanel.tsx` | `LessonExercisesPage.test.tsx`, `ExerciseTypeForm.test.tsx`; `test_admin_write_validation.py` |
| ADM-11 | Danh mục khóa | CRUD category | `categories:*` | Hoàn thiện 90% | `GET/POST /categories`, `PUT/DELETE /categories/{id}` | `ADW/pages/CategoriesPage.tsx`, `BE/routes/course_categories.py` | `CategoriesPage.test.tsx`; `test_course_categories_routes.py` |
| ADM-12 | IELTS tests | CRUD đề, validate gate trước publish, xem lượt thi, upload audio Listening (≤20 MB), panel provenance | `ielts:*` | Hoàn thiện 85% | `/admin/ielts/tests*`, `/validate`, `/attempts`, `/upload-audio` | `ADW/pages/IeltsTestsPage.tsx`, `IeltsProvenancePanel.tsx`, `BE/routes/admin_ielts.py` | `IeltsTestsPage.test.tsx`, `IeltsProvenancePanel.test.tsx`; `test_ielts_provenance.py` |
| ADM-13 | Topics (chat theo chủ đề) | Liệt kê, xem, tạo/ghi đè, gợi ý meta, draft bằng AI — qua proxy (giữ `X-Admin-Key` khỏi browser) | `topics:*` | Một phần 70% | `/admin/ai-proxy/topics*` | `ADW/pages/TopicsPage.tsx`, `BE/routes/admin_ai_proxy.py` | `TopicsPage.test.tsx`; `test_admin_ai_proxy_routes.py` |
| ADM-14 | Từ vựng | CRUD, bulk import | `content:*` | Hoàn thiện 85% | `/admin/vocabulary*` | `ADW/pages/VocabularyPage.tsx` | `VocabularyPage.test.tsx` |
| ADM-15 | Content Lab (ngữ pháp / câu hỏi / đề thi) | CRUD + bulk import grammar, question bank, test exams | `content:*` | Hoàn thiện 85% | `/admin/grammar*`, `/admin/questions*`, `/admin/test-exams*` | `ADW/pages/ContentLabPage.tsx`, `lib/questionForm.ts` | `ContentLabPage.test.tsx`; `test_admin_questions_filter.py` (bulk-import test-exams: không thấy test) |
| ADM-16 | Content QA Queue | Hàng đợi job Content Agent: preview, sửa record, apply/retry/cancel | `content_agent:*` | Hoàn thiện 85% | `/admin/content-agent/*` | `ADW/pages/ContentQaQueuePage.tsx`, `lib/contentAgentApi.ts` | `ContentQaQueuePage.test.tsx`, `JobPolling.test.tsx` |
| ADM-17 | KG Prerequisites | (xem CAG-10) | `knowledge_graph:*` | Hoàn thiện 85% | `/admin/kg/prerequisites*` | `ADW/pages/KgPrerequisitesPage.tsx` | `KgPrerequisitesPage.test.tsx` |
| ADM-18 | Content Analytics | Hiệu quả nội dung, hiệu quả từ vựng | `analytics:read` | Hoàn thiện 75% | `GET /admin/analytics/content-performance`, `/vocabulary-effectiveness` | `ADW/pages/ContentAnalyticsPage.tsx` | **không có test web**; `test_vocabulary_effectiveness_ranking.py` |
| ADM-19 | Activation funnel + Learning outcomes | Funnel kích hoạt; panel delayed retention (Wilson CI), ERR_k, productive_grading | `analytics:read` | Hoàn thiện 85% | `GET /admin/analytics/dashboard/activation-funnel`, `GET /admin/analytics/learning-outcomes` | `ADW/pages/ActivationFunnelPage.tsx`, `components/LearningOutcomesPanel.tsx` | `ActivationFunnelPage.test.tsx`, `LearningOutcomesPanel.test.tsx` |
| ADM-20 | Achievements | CRUD huy hiệu, upload ảnh badge, preset/gợi ý | `achievements:*` | Hoàn thiện 90% | `/admin/achievements*`, `/admin/upload/badge` | `ADW/pages/AchievementsPage.tsx`, `lib/badgePresets.ts` | `AchievementsPage.badge.test.ts`, `.upload.test.tsx`; `test_badge_upload_permissions.py` |
| ADM-21 | Shop | CRUD item, form sinh từ `ITEM_TYPE_REGISTRY`, upload icon | `shop:*` | Hoàn thiện 90% | `/admin/shop*`, `GET /gamification/item-types`, `/admin/upload/shop-icon` | `ADW/pages/ShopPage.tsx`, `BE/core/shop_catalog.py` | `ShopPage.test.tsx` |
| ADM-22 | Ranking agent | Job do beat tạo (vd `weekly_settlement`): xem, apply, cancel, retry | `ranking:*` | Hoàn thiện 80% | `/admin/ranking-agent/jobs*` | `ADW/pages/RankingAgentPage.tsx` | **không có test web**; `test_ranking_agent_{routes,jobs,apply,engines}.py` |
| ADM-23 | Notification campaign | Tạo job (AI viết copy), apply (gửi), cancel, retry | `notifications:*` | Hoàn thiện 80% | `/admin/notification-campaign/jobs*` | `ADW/pages/NotificationCampaignPage.tsx`, `components/notification-campaign/` | **không có test web**; `test_notification_campaign_{jobs,apply,sender,ai_copy,schemas}.py` (test ở tầng service) |
| ADM-24 | Banner ads | CRUD banner + upload ảnh | `banners:*` | Hoàn thiện 90% | `GET/POST /banners`, `PUT/DELETE /banners/{id}`, `/admin/upload/banner` | `ADW/pages/AdsPage.tsx`, `BE/routes/banners.py` | `AdsPage.test.tsx`; `test_banner_crud.py`, `test_banner_upload.py` |
| ADM-25 | Audit logs | Lọc, facets, export CSV (giới hạn `_CSV_MAX_ROWS`) | `rbac:read` | Hoàn thiện 85% | `GET /admin/rbac/audit-logs`, `/facets`, `/export` | `ADW/pages/LogsPage.tsx` | `LogsPage.test.tsx`; `test_audit_log_views.py`, `test_admin_audit.py` |
| ADM-26 | Roles & permissions | Xem role/permission; tạo/xóa role, gán quyền (super) | `rbac:read`, super | Hoàn thiện 85% | `/admin/rbac/roles*`, `/permissions`, `/me/permissions` | `ADW/pages/RolesPermissionsPage.tsx`, `components/CreateRoleDialog.tsx` | `RolesPermissionsPage.test.tsx`; `test_admin_rbac_security.py`, `test_permissions.py` |
| ADM-27 | Ops Center | Nhóm lỗi (mute = super), schema drift, reminders, product events, content-agent health, productive grading, Celery, backups, integration health, quota (reset = super), YouTube pool (cấu hình = super) | `ops:read`, super | Hoàn thiện 85% | `/admin/ops/*`, `/admin/quota-usage`, `/admin/quota-reset/{api}`, `/admin/youtube-pool`, `/health/integrations` | `ADW/pages/OpsCenterPage.tsx`, `components/ops/ProductiveGradingPanel.tsx`, `lib/opsApi.ts`, `BE/routes/admin_ops.py`, `admin_ops_errors.py`, `admin_system.py` | `OpsCenterPage.test.tsx`, `ProductiveGradingPanel.test.tsx`; `test_admin_ops.py` (`/ops/backups`: không thấy test) |
| ADM-28 | Monitoring | CPU/RAM, sức khỏe service, DB stats, request stats | `ops:read` | Hoàn thiện 80% | `GET /admin/monitoring/{system,services,db-stats,request-stats}` | `ADW/pages/MonitoringPage.tsx`, `BE/routes/monitoring.py` | `MonitoringPage.test.tsx`; `test_monitoring_routes.py` |
| ADM-29 | AI Monitoring | Chat metrics theo cửa sổ, spool quan sát, LLM key pool, dashboard ai-service | `ops:read` | Hoàn thiện 80% | `/admin/ai-proxy/monitoring/*` | `ADW/pages/AiMonitoringPage.tsx`, `lib/aiApi.ts` | `AiMonitoringPage.test.tsx` |
| ADM-30 | AI Quality | Tổng hợp audit event ai-service (Redis, 14 ngày) | `ops:read` | Hoàn thiện 75% | `GET /ai-audit/quality-summary` (+ `POST /ai-audit/events` từ ai-service, secret header) | `ADW/pages/AiQualityDashboardPage.tsx`, `BE/routes/ai_audit.py` | `AiQualityDashboardPage.test.tsx`; `test_ai_audit_routes.py` |
| ADM-31 | System settings | Cấu hình mail báo lỗi (+gửi thử), gem-limits (super), system info | `ops:read`, super | Hoàn thiện 85% | `/admin/ops/error-report/*`, `PUT /admin/gem-limits`, `GET /admin/system-info` | `ADW/pages/SystemSettingsPage.tsx` | `SystemSettingsPage.test.tsx` |
| ADM-32 | Super dashboard | Tổng quan super admin (health, LLM keys, spool, system info) | Super (route) | Hoàn thiện 75% | các endpoint monitoring trên | `ADW/pages/SuperAdminDashboard.tsx` | **không có test** |
| ADM-33 | Quản lý admin | Danh sách admin/super, tìm user, khóa/mở admin, cấp role | Super | Hoàn thiện 75% | `GET /admin/users?role=1|2`, `PUT /admin/users/{id}/status|role` | `ADW/pages/AdminManagementPage.tsx`, `lib/roleGrant.ts` | **không có test** |
| ADM-34 | Partner keys | Cấp (hiện key 1 lần), thu hồi | Super | Hoàn thiện 80% | `GET/POST /admin/partner-keys`, `POST /{pk}/revoke` | `ADW/pages/PartnerKeysPage.tsx`, `BE/routes/admin_partner_keys.py` | `PartnerKeysPage.test.tsx`; `test_admin_partner_keys.py`, `test_partner_auth.py` |
| ADM-35 | "Database" | Thực chất = system info + spool + health backend (không thao tác DB) | Super | Một phần 50% | `GET /admin/system-info`, spool, `/health` | `ADW/pages/DatabasePage.tsx` | **không có test** |
| ADM-36 | AI Models | LLM key pool + monitoring dashboard (chỉ đọc) | Super | Một phần 60% | `/admin/ai-proxy/monitoring/{llm-keys,dashboard}` | `ADW/pages/AiModelsPage.tsx` | **không có test** |
| ADM-37 | Route units/lessons rời | `/admin/units`, `/admin/lessons` không có courseId, đã gỡ khỏi menu (`App.tsx:67`) | — | Code chết một phần | — | `ADW/App.tsx:128-129` | — |
| ADM-38 | Admin password/OTP login (backend) | `POST /auth/admin/login|request-otp|verify-otp` sau cờ `ADMIN_CODE_LOGIN_ENABLED=False`; kể cả bật thì token `method="password"` bị `_require_backend_session` từ chối | — | Shadow-Flag OFF / Code chết | `/auth/admin/*` | `BE/routes/auth.py:1107-1360`, `BE/core/config.py:165` | — |

##### 1.3.b Admin mobile (`flutter-app/lib/features/admin`, 87 file .dart) — mượn session learner (phải là Google)

| Mã | Màn hình | Mô tả / giới hạn | Mức | API | File | Test |
|---|---|---|---|---|---|---|
| ADM-M01 | Cổng vào panel | Mở từ profile learner có role admin; chặn khi không phải Google (`mayUsePanel`, `needsGoogleSignIn`) | Hoàn thiện 90% | `/users/me`, `/admin/rbac/me/permissions` | `ADMm/features/auth/data/auth_repository.dart:17-62`, `presentation/admin_gate_screens.dart` | `admin_gate_screens_test`, `admin_google_session_test`, `auth_provider_test`, `admin_router_redirect_test` |
| ADM-M02 | Dashboard | KPI, engagement, user growth | Hoàn thiện 85% | `/admin/analytics/dashboard/*` | `features/dashboard/presentation/dashboard_screen.dart` | `admin_shell_test` (chưa chắc phủ) |
| ADM-M03 | Curriculum (course/unit/lesson) | Tạo/sửa, không xóa | Hoàn thiện 80% | `/admin/courses|units|lessons` | `features/curriculum/` | `content_screens_test`, `content_repositories_test` |
| ADM-M04 | Lesson exercises | Sửa exercise (có `arrange_bank`) | Hoàn thiện 80% | `/admin/lessons/{id}` | `features/lesson_exercises/` | `lesson_exercises_models_test`, `arrange_bank_test` |
| ADM-M05 | Categories, Topics, IELTS (chỉ xem + validate), Vocabulary, Grammar/Questions/Tests, Content Lab | CRUD không xóa | Hoàn thiện 75% | tương ứng | `features/{categories,topics,ielts,vocabulary,grammar,content_lab}/` | `content_lab_models_test`, `content_screens_test` (độ phủ từng màn: chưa chắc) |
| ADM-M06 | Content QA | Xem job, preview, sửa record, tạo job, apply/retry/cancel | Hoàn thiện 80% | `/admin/content-agent/jobs*` | `features/content_qa/` | `content_qa_screen_test`, `content_qa_models_test`, `agent_jobs_screens_test` |
| ADM-M07 | Users + chi tiết + tặng gem | Bật/tắt tài khoản, xem ví/kho/premium, **tặng gem** | Hoàn thiện 80% | `/admin/users*`, `/gift` | `features/users/` | `users_screen_test`, `user_detail_screen_test`, `users_repository_test` |
| ADM-M08 | Gem ledger | Chỉ đọc grants + limits | Hoàn thiện 85% | `/admin/gem-grants`, `/admin/gem-limits` | `features/gem_ledger/` | `gem_ledger_screen_test` |
| ADM-M09 | Achievements & Shop | CRUD không xóa, bật/tắt | Hoàn thiện 80% | `/admin/achievements`, `/admin/shop`, `/gamification/item-types` | `features/gamification/` | `achievements_shop_screen_test` |
| ADM-M10 | Ads, Logs, Notification campaign, Ranking agent | Ads CRUD; campaign/ranking **apply được từ điện thoại** | Hoàn thiện 80% | tương ứng | `features/{ads,system_logs,notification_campaign,ranking_agent}/` | `ads_screen_test`, `audit_log_entry_test`, `notification_campaign_models_test`, `ranking_agent_models_test` |
| ADM-M11 | System (Ops, Monitoring, AI quality, Roles, System health, Settings, Super dashboard, Admin management) | Chỉ đọc | Hoàn thiện 80% | `/admin/ops/$name`, `/admin/monitoring/$name`, `/health/integrations`, `/ai-audit/quality-summary`, `/admin/rbac/*` | `features/system/data/system_repository.dart`, `features/super_admin/`, `features/system_settings/` | `system_repository_test`, `system_screens_test`, `system_models_test` |
| ADM-M12 | Link sang web admin | Hành động bị loại (delete, bulk, upload, money) mở web | Hoàn thiện | — | `open_in_web_admin` tile | `open_in_web_admin_tile_test` |

#### 1.4 MCP — `mcp-server/` (stdio, dành cho IDE, **không** chạy trong runtime app)

| Mã | Tên | Mô tả | Mức | File | Test |
|---|---|---|---|---|---|
| MCP-01 | `manage_i18n_key` | Ghi key vào 7 file `flutter-app/assets/i18n/*.json`, chèn fallback tiếng Anh vào ngôn ngữ khác | Hoàn thiện 70% (ghi đè cả file, không đụng `locale_keys.g.dart` hand-appended) | `tools/i18n_manager.py` | `tests/test_full.py` (chưa chắc) |
| MCP-02 | `search_web` | Tavily search (cần `TAVILY_API_KEY`) | Hoàn thiện 70% | `tools/web_search.py` | — |
| MCP-03 | `get_backend_schema` | Đọc schema backend theo filter | Hoàn thiện 60% | `tools/backend_schema.py` | — |
| MCP-04 | `list_flutter_screens` | Liệt kê màn hình Flutter theo feature | Hoàn thiện 60% | `tools/flutter_utils.py` | — |
| MCP-05 | Resources `lexilingo://learner_profile/{id}`, `conversation/{sid}`, `lesson_context/{lid}` | Gọi backend/ai-service bằng token cấu hình; profile chỉ trả khi id trùng `/users/me` | Hoàn thiện 70% | `resources/*.py`, `utils/api_client.py` | `test_resources.py`, `test_security_configuration.py` (CI job `ci.yml:395+`) |
| MCP-06 | Handlers Gemini/Qwen/Whisper/Piper | Không được `server.py` import | **Code chết** | `handlers/*.py` (557 dòng) | — |
| MCP-07 | README tool `query_knowledge_graph` | Ghi trong README nhưng không tồn tại; 4 tool thật không có trong README | Tài liệu sai | `mcp-server/README.md` | — |

#### 1.5 INT — Tích hợp, partner API, well-known, contracts

| Mã | Tên | Mô tả | Actor | Mức | API | File | Test |
|---|---|---|---|---|---|---|---|
| INT-01 | Partner read-only API | 30 route bọc lại route public (courses, categories, lesson content/context, vocab, game categories, news + quiz, podcasts, books + quiz, youtube); OpenAPI riêng `/integrations/openapi.json`; rate-limit fail-closed (`middleware.py:101`) | Đối tác (header `X-LexiLingo-API-Key`) | Hoàn thiện 75% | `GET /api/v1/integrations/*` | `BE/routes/integrations.py`, `BE/core/partner_auth.py`, `BE/main.py:360-397` | `test_integration_partner_routes.py`, `test_integration_courses_api.py`, `test_partner_auth.py` |
| INT-02 | Partner key lifecycle | SHA-256 hash, key hiện 1 lần, nhiều key/owner để xoay vòng, expires/revoke | Super | Một phần 70% | `/admin/partner-keys*` | `BE/routes/admin_partner_keys.py`, `BE/models/partner.py:19-29` | `test_admin_partner_keys.py` |
| INT-03 | Well-known (App Links / Universal Links) | `assetlinks.json`, `apple-app-site-association` (fingerprint/team id mặc định trong config) | OS | Hoàn thiện 90% | `GET /.well-known/*` | `BE/routes/well_known.py`, `BE/core/config.py:462-464` | `test_well_known_routes.py` |
| INT-04 | Integration health | Probe thật ra NewsAPI/YouTube/Groq… | Admin | Hoàn thiện 80% | `GET /health/integrations` | `BE/routes/health.py:71`, `BE/services/integration_health.py` | `test_integration_health.py` |
| INT-05 | Internal service APIs | Entitlement cho ai-service, ingest lỗi, KG edges, AI audit ingest (secret header) | ai-service/worker | Hoàn thiện 85% | `/internal/entitlements/{uid}`, `/internal/ops/errors:batch`, `/internal/kg/prerequisite-edges`, `/ai-audit/events` | `BE/routes/internal_*.py`, `ai_audit.py` | `test_ai_audit_routes.py`, … |
| INT-06 | Contract `exercise-types-v1.json` | Nguồn chung loại exercise cho admin web, backend, ai-service | Dev | Hoàn thiện 95% | — | `contracts/content-agent/exercise-types-v1.json` (dùng ở `BE/models/course.py`, `AI/services/content_agent/generator.py`, `ADW/lib/adminApi.ts`) | `test_content_contract_parity.py` (cả 2 service), `contentContracts.test.ts` |
| INT-07 | Contract `course-artifact-v2`, `source-record-v2` | Schema artifact Content Agent | Dev | Hoàn thiện 80% | — | `contracts/content-agent/*.schema.json` | `test_content_contract_parity.py` |
| INT-08 | Contract `trace-cag/external-analyze-v1` | Schema "TraceCAG external analyze", `$id` `learning-english.local` | — | Code chết | — | `contracts/trace-cag/external-analyze-v1.schema.json` | — |
| INT-09 | `VITE_API_KEY` → `X-Api-Key` | Admin web gửi header nếu cấu hình; backend chỉ cho phép trong CORS | — | Code chết | — | `ADW/lib/api.ts:150,239`, `ADW/lib/env.ts:38`, `BE/main.py:313` | — |

---

## Phần F — Thuật toán đang chạy (ALG-01 … ALG-22)

Xem [04 — Thuật toán & chiến lược](04_THUAT_TOAN_CHIEN_LUOC.md).

## 4. Ràng buộc & giả định

- Chỉ câu trả lời được server chấm mới được làm thay đổi điểm kỹ năng, mastery, lỗi của người học và certified level. Nói và viết hiện **không được đo** (`UNMEASURED_SKILLS`).
- Đáp án không bao giờ được gửi xuống client trước khi chấm (lessons, games protocol 2, quiz nội dung).
- Một lesson chỉ chơi được khi `content.exercises` không rỗng; publish khóa học phải qua cổng `content_evidence.course_readiness`.
- Sinh văn bản phụ thuộc Groq (`qwen3.8-27b`, `reasoning_effort: "none"` cho chat).
