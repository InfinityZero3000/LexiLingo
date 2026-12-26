# 07. Thuật toán và chiến lược sản phẩm: LexiLingo so với Duolingo

> Phạm vi: đọc mã nguồn (bản sạch `LexiLingo-wt/system-audit`, nhánh `dev`, 25/12/2026), không sửa code.
> Mọi nhận định về LexiLingo đều dẫn file/hàm. Mọi nhận định về Duolingo và về nghiên cứu đều kèm nguồn công khai. Nguồn nào chưa kiểm chứng được thì ghi rõ.
> Bối cảnh dữ liệu: lượng quan sát thật còn rất ít, nên kế hoạch ưu tiên các mô hình có prior, có pooling, cập nhật online và rẻ, đồng thời ghi rõ ngưỡng dữ liệu cần có trước khi nâng cấp lên mô hình học sâu.

---

## 0. Tóm tắt điều hành

1. Nền tảng đo lường của LexiLingo **trung thực hơn nhiều app cùng phân khúc**: chỉ bằng chứng do server chấm mới được tính, bài tự chấm chỉ được xếp lịch, chat chỉ tính là hoạt động, có chỉ số delayed retention làm north-star và có nghiên cứu ngẫu nhiên hóa trong từng learner đã đăng ký trước. Đây là tài sản lớn nhất. Không nên phá nó để đổi lấy thuật toán "ngầu".
2. Gần như mọi tham số đều **chỉnh tay**: delta-FSRS v5 (`LEARNING_RATE=0.45`, `STABILITY_GROWTH=0.45`, `SPACING_BONUS=1.6`), EMA của skill score (`decay 0.95`), trọng số tuyến tính trong recommender, ngưỡng phần trăm của placement. Hệ thống chưa có vòng lặp nào **học tham số từ dữ liệu**.
3. Bài thi lên trình (level exam) nên chuyển sang dạng thích ứng (CAT) để đo chính xác hơn với ít câu hơn. Bản sửa nhanh đã lên ở #1201 và #1224.
4. Khoảng cách lớn nhất với Duolingo **không nằm ở scheduler**. Nó nằm ở chỗ **không có lựa chọn bài tập thích ứng trong phiên học**: bài học là danh sách cố định, mỗi câu trả lời một lần, không hỏi lại câu sai, không ước lượng độ khó của item. Duolingo dùng Birdbrain đúng cho việc này.
5. Có ba nâng cấp lợi ích cao, chi phí thấp, chạy được ngay với dữ liệu nhỏ: (a) **Elo/IRT online cho item và learner**, (b) **CAT kèm dừng tuần tự (SPRT) cho placement và level exam**, (c) **trình ghép phiên (session composer)** trộn ôn tập đến hạn, item ở vùng p(đúng)≈0.7–0.85 và hỏi lại câu sai. Ba thứ khác cần chờ dữ liệu: FSRS theo từng người (cần khoảng 400+ review mỗi người), knowledge tracing học sâu (cần hàng nghìn learner) và LTR cho recommender (cần hàng nghìn impression có nhãn).
6. Để thắng thương mại ở Việt Nam, không nên đánh Duolingo bằng tính năng gamification. Nên chọn **"gia sư AI hiểu lỗi của người Việt và đưa bạn tới band IELTS/CEFR được chứng nhận"**: chẩn đoán lỗi theo L1 tiếng Việt, IELTS, Lexi có trí nhớ, kết quả học đo được. Đây là những thứ Duolingo không tập trung, còn ELSA và Prep mới làm từng mảng.

---

## 1. Kiểm kê thuật toán hiện có (ALG-01 … ALG-22)

Ký hiệu: **[M]** = có số đo trong repo/CLAUDE.md, **[L]** = điểm yếu suy ra từ code (likely), chưa đo.

### ALG-01: Delta-FSRS v5 (trạng thái khái niệm: mastery, stability, difficulty)
- **File:** `backend-service/app/services/learner_state.py` (`evolve_state`, `_retrievability`, `_interval_days`, `_spacing_weight`, `_initial_stability`, `grade_to_observation`). Điểm vào duy nhất: `record_concept_observation`.
- **Làm gì:** đường quên dạng power-law kiểu FSRS, `R(t) = (1 + 19/81 · t/S)^-0.5`, với R(S)=0.9. Khoảng ôn bằng nghịch đảo của R tại `TARGET_RETENTION=0.9`. Stability tăng theo hệ số `1 + 0.45·evidence·(1−D)·(1 + 1.6·(1−R))`. Khi quên (lapse), stability giảm về mức khởi tạo. Mastery cập nhật theo delta-rule `m ← m + evidence·0.45·(target − m)`. Evidence được nhân với `FORMAT_CONFIDENCE` (MCQ 0.65, true/false 0.45, gõ phím 1.0) và với `_spacing_weight` (học dồn chỉ được 15%). Câu tự chấm (`self_grade`) chỉ xếp lịch, không đổi mastery.
- **Điểm mạnh:** trạng thái nhỏ (không lưu lịch sử), thuần hàm nên replay được, đã chặn học dồn (v4) và bấm "Easy" để lấy mastery (v5), có thể replay theo `algorithm_for` cho nghiên cứu.
- **Điểm yếu:**
  - [M] Mọi hằng số đều chỉnh tay. Mô hình có dạng FSRS nhưng không phải FSRS-5/6: không có 19–21 tham số đã fit trên dữ liệu lớn, không có optimizer. CLAUDE.md ghi R(t) thô của FSRS cho **Brier kém hơn cả tỉ lệ đúng Laplace của chính learner**, cả trong mô phỏng lẫn dữ liệu local.
  - [L] `mastery_probability` không phải là xác suất đã hiệu chuẩn (delta-rule, không có slip/guess). Recommender (`mastery_gap`) và overlay của TRACE-CAG lại dùng nó như xác suất.
  - [L] `difficulty` là của cặp (learner, khái niệm), không có độ khó của item/khái niệm dùng chung cho mọi người. Mọi learner mới đều bắt đầu với D=0.5.
  - [L] `get_due_concepts_for_user` sắp theo `next_review_at ASC` (quá hạn lâu nhất trước). Khi tồn đọng nhiều, thứ tự này chưa chắc tối ưu. Cần mô phỏng, không nên giả định.

### ALG-02: Skill score theo EMA (thang CEFR 0–100 cho từng kỹ năng)
- **File:** `backend-service/app/services/proficiency_service.py` (`calculate_skill_score`, `weighted_overall`, `weighted_confidence`, `evidence_ceiling`, `SKILL_WEIGHTS`). Bộ lọc là `is_objective_evidence`, gọi từ `exercise_evidence.record_exercise_results_for_user`.
- **Làm gì:** mỗi câu trả lời tạo một bước EMA, kích thước bước bằng `0.05 × hệ số độ khó theo CEFR` (tối đa 0.15). Đích của bước là `score × điểm sàn của level kế tiếp`. Câu dễ trả lời đúng thì không làm điểm thay đổi. Độ tin cậy bằng `min(1, n/50)`.
- **Điểm mạnh:** đã sửa nhiều lỗi thật (một câu đúng thành 100, gửi theo batch được lợi, độ khó bị cắt trần). Không phụ thuộc thứ tự câu.
- **Điểm yếu:** [L] độ khó của item chỉ là **nhãn CEFR của nội dung**, không được ước lượng từ dữ liệu. Một câu "B1" dễ như A1 vẫn được tính là B1. Độ tin cậy là số đếm, không phải sai số chuẩn. Không có mô hình đo lường (IRT), nên không trả lời được câu "điểm 62 ± bao nhiêu".

### ALG-03: Placement test
- **File:** `backend-service/app/routes/proficiency.py` (`PLACEMENT_QUESTIONS` hard-code 20 câu A1–C2, `chance_corrected_percentage`, `PLACEMENT_LEVEL_THRESHOLDS` 20/35/50/65/80%).
- **Điểm mạnh:** đã hiệu chỉnh xác suất đoán mò, đoán mò sẽ ra A1.

### ALG-04: Level exam (thi lên trình độ chứng nhận)
- **File:** `backend-service/app/services/level_exam_service.py` (`build_paper`, `grade`, `SECTION_SIZE=5`, `DEFAULT_PASS_PERCENT=70`, `COOLDOWN=24h`, `seen_question_ids`).
- **Làm gì:** mỗi section ứng với một level, gồm 5 câu MCQ. Đậu khi `correct·100 ≥ 70·total`, tức cần **4/5**. Kết quả là level cao nhất trong chuỗi section đậu liên tiếp.

### ALG-05: Mở bài theo thứ tự (sequential unlock)
- **File:** `backend-service/app/services/lesson_unlock.py`. Lesson mở sau khi lesson trước đậu (`pass_threshold` mặc định 80%).
- **Điểm yếu [L]:** không có "test out" thích ứng theo khái niệm, không bỏ qua phần đã thành thạo, không đưa người học quay lại phần yếu.

### ALG-06: Chấm bài và hiển thị bài học
- **File:** `backend-service/app/routes/learning.py` (`_public_exercise`, `_normalize_answer`, `submit_answer`). Đáp án không gửi về client trước khi chấm.
- **Điểm yếu [L]:** thứ tự bài tập theo nội dung, **mỗi câu chỉ được trả lời một lần**. Không hỏi lại câu sai trong phiên (Duolingo có), không chọn bài theo độ khó cá nhân.

### ALG-07: Sổ lỗi sai (mistake notebook) và learner errors
- **File:** `backend-service/app/services/mistake_notebook_service.py`, `learner_error_service.py`. Lưu theo `question_hash`, upsert.
- **Điểm yếu [L]:** không có phân loại lỗi theo L1 tiếng Việt (mạo từ, thì, số nhiều, âm cuối…), dù đây chính là chỗ tạo khác biệt sản phẩm (xem §4).

### ALG-08: RecSys v2 (backend lọc, ai-service xếp hạng)
- **File:** backend `rec_policy.py` (quota theo CEFR, ví dụ B1: 2 A2 / 6 B1 / 2 B2, thích ứng theo tỉ lệ đạt), `rec_ranking.py`, `recommendation_service.py`. ai-service `rec_graph/scoring_v2.py` (`VOCAB_WEIGHTS`, `COURSE_WEIGHTS`), `scoring.py` (`mmr_rerank` λ=0.75, `recency_penalty` half-life 48h, `DEFAULT_WEIGHTS` có slot `sequential=0`).
- **Làm gì:** điểm của item là trung bình có trọng số của các tín hiệu đang có (`cefr_fit`, `mastery_gap`, `topic`, `goal_fit`, `skill_fit`, `similarity`, `novelty`). Tín hiệu thiếu không bị tính là 0. Sau đó đa dạng hóa bằng MMR.
- **Điểm mạnh:** xử lý đúng dữ liệu thiếu, có fallback khi AI lỗi hoặc chậm quá 4 giây, cache, rollout theo hash UUID. Audit R1–R7 đã sửa.
- **Điểm yếu:** [M] `RECSYS_ROLLOUT_PERCENT=0` nên **v2 chưa phục vụ ai**. p95 khi trúng cache là 350 ms, chưa đạt mục tiêu 150 ms. [L] Trọng số chỉnh tay, phản hồi `known|skip|open|save` được ghi lại nhưng **không có vòng lặp học trọng số**. `mastery_gap` dùng mastery chưa hiệu chuẩn (xem ALG-01).

### ALG-09: Lexi chat, TRACE-CAG và overlay learner KG
- **File:** `ai-service/api/services/trace_cag/`, `learner_overlay.py` (forgetting_risk = 1−R(t), dùng cùng đường cong với backend), `concept_cards.py` (thẻ theo khái niệm × level × band, 240 thẻ v1, chế độ shadow).
- **Điểm mạnh:** chat không làm thay đổi mastery (đúng nguyên tắc). Metric không chứa văn bản. Có thí nghiệm RQ5/RQ6 với CI bootstrap.
- **Điểm yếu:** [M] chỉ có khoảng 24 cạnh `prerequisite_of` nên prerequisite_readiness gần như không tác dụng. Lần build đầu chỉ verified 19% thẻ. Judge cùng họ model với answerer, nên chỉ đóng vai trò chặn hồi quy.

### ALG-10: Chấm bài viết (shadow)
- **File:** `ai-service/api/services/lesson_grader.py` (rubric CEFR 4 tiêu chí, `lesson-grader-v2`), `writing_features.py` (9 đặc trưng từ vựng, ρ khoảng 0.55–0.58 trên ELLIPSE), backend `lesson_productive_grading.py`, `productive_grade_stats.py`.
- **Điểm mạnh:** abstain thay vì đoán, có benchmark ELLIPSE, có bộ nhãn 2 người chấm, QWK, false pass kèm Wilson bound.
- **Điểm yếu:** [M] chưa có nhãn người chấm của chính LexiLingo (cần 60+ nhãn, và khoảng 190 mẫu người chấm đánh trượt mới kiểm được cổng false-pass 2%). Kết quả chấm **chưa được dùng ở đâu**.

### ALG-11: Chấm nói (shadow)
- **File:** `lesson_grader.py` (`100 × (1 − WER)` trên transcript Whisper tiny.en so với câu cần đọc).
- **Điểm yếu:** [M] trên speechocean762: ρ=0.61 nhưng **abstain 33%**, tập trung ở người yếu (80% người có điểm chuyên gia 0–1 bị abstain). Chỉ đo mức nghe hiểu được (intelligibility), không đo phát âm. Không có GOP hay đánh giá theo âm vị.

### ALG-12: Rank tier
- **File:** `backend-service/app/services/rank_service.py`. Tier = min(tier theo level số, tier tối đa CEFR cho phép). Không bao giờ hạ (`rank_for_user`).

### ALG-13: Weekly league theo cohort
- **File:** `league_settlement.py` (`COHORT_SIZE` 30, chia gems 50/30/20/10, `MIN_PAID_COHORT=5`, `MIN_WEEK_XP=100`, `MIN_ACTIVE_DAYS=2`, `HELD_ABOVE_XP=5000`), `streak_service.record_weekly_leaderboard_activity`.
- **Điểm mạnh:** chống gian lận tốt (tuần chỉ tính XP gốc, không tính thành tích, xếp ghế dưới advisory lock).

### ALG-14: Streak và streak freeze
- **File:** `streak_service.py` (`update_user_streak`, tự dùng `freeze_count` khi lỡ 1 ngày), `streak_state.py`.
- **Điểm yếu [L]:** không có streak repair, không có "earn back", không có mục tiêu ngày thích ứng. Duolingo đã A/B test nhiều biến thể của cơ chế này (xem §2).

### ALG-15: Daily quests
- **File:** routes/services challenges (`DAILY_CHALLENGE_TEMPLATES`, đúng 1 quest nội dung/ngày, `CONTENT_QUEST_SOURCES`).
- **Điểm yếu [L]:** chọn template ngẫu nhiên, chưa cá nhân hóa độ khó theo hành vi (ví dụ mục tiêu bằng trung vị phút 7 ngày gần nhất × 1.1).

### ALG-16: Chính sách XP và chống farm
- **File:** `xp_service.record_xp_reward`, `content_xp_policy.py` (`CONTENT_BUDGET` 4/15 phút, 16/60 phút), `game_play_service.decayed_xp` (`xp >> k`), XP flashcard cố định 10, tối đa 30 lần/ngày.
- **Đánh giá:** chắc chắn. Đây là "thuật toán" phòng thủ, không cần nâng cấp, chỉ cần theo dõi.

### ALG-17: Chấm game ở server và FSRS cho game
- **File:** `game_play_service.py` (`attempt`, `MAX_RETRY_MISSES=3`, `SECONDS_PER_ITEM`), `game_fsrs_service.record_game_vocab_lapse`.

### ALG-18: Nhắc học và thông báo
- **File:** backend `reminder_service.py` (giờ do người dùng chọn, `compute_next_check_at`), `nurture_service.py` (`select_activation`, `select_streak_risk`, `select_weekly`), `notification_campaign/segmenter.py`. ai-service `notification_agent/nodes.py`.

### ALG-19: Đánh giá hiệu quả học tập
- **File:** `learning_effectiveness_eval.py` (Hake g, Cohen d, bootstrap CI, ERR_k, Brier skill score, `delayed_retention` với Wilson CI, `ancova_treatment_effect`), `learning_eval_*`.
- **Đánh giá:** là điểm mạnh hiếm có. Đây nên là "trọng tài" cho mọi nâng cấp thuật toán ở §3.

### ALG-20: Content agent và cổng chất lượng
- **File:** `content_agent/item_rules.py` (`item-rules-v3`), blind second pass (`blind-answer-v1/v2`), `content_evidence.course_readiness`, ai-service `/internal/cefr-profile`.
- **Điểm yếu:** [M] CLAUDE.md ghi judge cùng model bỏ sót lỗi "hai đáp án chấp nhận được". Item chưa có thống kê tâm trắc sau khi ra mắt (p-value, độ phân biệt, distractor chết).

### ALG-21: Embedding và MiniLM retrieval
- **File:** `embedding_service_v3.py`, `retrieval_service_v3.py`, `_vector_cache`.
- **Đánh giá:** đủ dùng. Chi phí đã tối ưu (1.47 s lần đầu, 0.04 s sau đó).

### ALG-22: IELTS paper builder và chấm IELTS
- **File:** `ielts_paper_builder.py`, `ielts_scoring.py`, ai-service `ielts_grader.py`. Chỉ có Reading được sinh tự động.
- **Điểm yếu [L]:** chưa quy đổi band theo IRT, chưa có Listening.

---

## 2. Phân tích khoảng cách so với Duolingo

| Năng lực | Duolingo (công khai) | LexiLingo | Gap | Ưu tiên |
|---|---|---|---|---|
| Mô hình trí nhớ | HLR, công bố 2016: hồi quy half-life từ đặc trưng, fit trên 13 triệu vết học [1]. Hiện gộp vào Birdbrain [3] | Delta-FSRS chỉnh tay, không fit (ALG-01) | Trung bình. Đường cong đúng dạng nhưng tham số chưa học | P1 |
| Chọn bài tập theo cá nhân | Birdbrain dự đoán xác suất đúng của mỗi learner trên mỗi bài, rồi chọn và sắp bài trong phiên. Năm 2020 đã cá nhân hóa trên 20% số bài học [3][4] | Bài học cố định, không có độ khó item (ALG-06) | **Lớn** | **P0** |
| Hỏi lại câu sai trong phiên | Có (câu sai quay lại cuối bài) | Không, mỗi câu trả lời một lần | Lớn, chi phí rất thấp | **P0** |
| Đo trình độ | Duolingo Score (0–160, cùng thang với DET, gắn CEFR) [5] | Skill EMA và CEFR được chứng nhận | Trung bình. Có thang nhưng chưa có sai số | P1 |
| Thi thích ứng | DET: CAT, độ khó item ước lượng bằng ML, không cần pilot [6] | Placement 20 câu cố định, level exam 5 câu/section (ALG-03/04) | **Lớn** | **P0** |
| Thông báo | Bandit "sleeping, recovering" cho nội dung nhắc lặp lại [2] | Giờ cố định, chấm biến thể theo độ dài (ALG-18) | Lớn | P1 |
| Streak | Nhiều A/B test: tách mục tiêu ngày khỏi streak cho Day-14 +3.3%. Streak Wager cho Day-7 +14% (theo blog) [7][8] | Streak và freeze cơ bản | Trung bình | P1 |
| League | Thăng/xuống hạng hằng tuần, 10 hạng (nguồn thứ cấp, chưa có số liệu A/B công khai) | Cohort 30, không thăng/xuống (ALG-13) | Trung bình. Với vài chục learner thì chưa quan trọng | P2 |
| Hội thoại AI | Max: Roleplay, Explain My Answer, **Video Call với Lily** (công bố tại Duocon 2024, Android đầu 2025) [9][10] | Lexi chat, voice, TRACE-CAG, thẻ khái niệm | Nhỏ về công nghệ. Lexi có trí nhớ learner và KG | P2 (lợi thế nếu đẩy mạnh) |
| Phát âm | Bài nói chấm theo ASR (không công bố chi tiết) | 1−WER, abstain 33% (ALG-11) | Lớn so với ELSA, trung bình so với Duolingo | P1 |
| Chấm viết | Explain My Answer, phản hồi bằng GPT | Shadow, chưa dùng | Trung bình | P2 |
| Sinh nội dung | GPT-4 kèm chuyên gia duyệt, quy mô lớn [11] | Content agent, item rules, blind pass, cổng xuất bản | Nhỏ về quy trình, lớn về quy mô | P2 |
| Đo hiệu quả học | Nghiên cứu hiệu quả với đối tác bên ngoài | Delayed retention, nghiên cứu đăng ký trước | **LexiLingo mạnh hơn về độ minh bạch** | Giữ |
| L1 tiếng Việt | Khóa EN cho người Việt có, nhưng không chẩn đoán lỗi theo L1 | Có hạ tầng (learner errors, KG) nhưng chưa có taxonomy | Cơ hội khác biệt | **P0 chiến lược** |
| IELTS | Không (DET là sản phẩm cạnh tranh với IELTS) | Có Reading paper, IELTS scoring | **Cơ hội** | P0 chiến lược |

---

## 3. Đề xuất nâng cấp thuật toán (UPG-01 … UPG-12)

Nguyên tắc chung:
- **Trọng tài là ALG-19.** Mọi nâng cấp chỉ được bật sau khi (1) có đánh giá offline bằng replay hoặc mô phỏng **với mô hình bộ nhớ khác `evolve_state`** (quy tắc trong CLAUDE.md), và (2) có đánh giá online bằng delayed retention, Wilson CI và guardrail.
- **Shadow trước, bật sau.** Repo đã có mẫu này (concept cards, productive grading). Mọi mô hình mới nên ghi dự đoán vào một bảng rollup để so với kết quả thật trước khi được phép quyết định.
- **Ngân sách tính toán:** máy chủ nhỏ, nên mọi thứ online phải chạy O(1) cho mỗi request. Việc fit chạy batch ban đêm qua Celery beat (repo đã có beat).

### UPG-01: Ước lượng độ khó item và năng lực learner bằng Elo/IRT online ★ P0

- **Vấn đề:** độ khó hiện chỉ là nhãn CEFR (ALG-02). Không có p(đúng) theo từng learner × item, nên mọi chức năng thích ứng (UPG-03, 04, 09) đều không có đầu vào.
- **Thuật toán:** Elo kiểu Pelánek [12], về bản chất là IRT 1PL cập nhật online:
  ```
  p = σ(θ_u − b_i)                         # xác suất đúng
  θ_u ← θ_u + K_u(n_u)·(y − p)·w_fmt        # w_fmt = FORMAT_CONFIDENCE
  b_i ← b_i − K_i(n_i)·(y − p)·w_fmt
  K(n) = a / (1 + c·n)                      # bước giảm dần (Pelánek: a≈0.8, c≈0.05; cần tune)
  ```
  Với MCQ, dùng biến thể có xác suất đoán (3PL rút gọn): `p = g + (1−g)·σ(θ−b)` với `g = 1/len(options)`. Có thể thêm θ theo kỹ năng (θ_u,skill = θ_u + δ_u,skill) để vẫn ra được điểm theo từng kỹ năng.
  Khi đủ dữ liệu (≥ 200 câu trả lời/item cho một batch), fit lại **2PL bằng MML** (py-irt hoặc girth) mỗi tuần để có thêm độ phân biệt a_i. Elo online giữ vai trò cập nhật giữa các kỳ fit.
- **Dữ liệu và khởi đầu lạnh:** prior b_i lấy từ nhãn CEFR (A1=−2 … C2=+2.5 trên thang logit), cộng đặc trưng văn bản (độ dài, tần suất từ theo CEFR-J/lexicon sẵn có ở ai-service, loại bài) qua một hồi quy tuyến tính nhỏ. Đây chính là ý tưởng "ước lượng độ khó không cần pilot" của DET [6]. Prior θ_u lấy từ kết quả placement. **Với vài chục learner, Elo vẫn chạy được** vì nó không fit mà cập nhật dần từ prior. Chỉ cần chấp nhận b_i nhiễu, và dùng K_i nhỏ khi n_i còn ít. **Không fit 2PL trước khi có khoảng 200 câu trả lời/item.**
- **Gắn vào đâu:** bảng mới `item_calibration(item_key, b, a, n, updated_at)` và `learner_ability(user_id, skill, theta, n)`. Hàm thuần `services/item_response.py` (`expected_correct`, `elo_update`). Gọi trong `exercise_evidence.record_exercise_results_for_user`, ngay cạnh bộ lọc `is_objective_evidence` (chỉ bằng chứng do server chấm), cùng transaction. Item key cho lesson dùng `lesson_id:exercise_id`, cho question bank dùng `question_bank.id`, cho game dùng `reward_key`.
- **Chi phí:** 2 phép UPSERT cho mỗi câu trả lời, không đáng kể. Fit 2PL hằng tuần với vài nghìn item mất vài phút CPU.
- **Đánh giá:** offline là log-loss/AUC dự đoán câu trả lời kế tiếp (chia theo thời gian), so với baseline "tỉ lệ đúng của item" và "tỉ lệ đúng của learner". Online: độ lệch hiệu chuẩn (ECE) theo tuần, tương quan b_i với tỉ lệ đúng thật.
- **Rủi ro:** Elo bị lệch và có phương sai phụ thuộc ngữ cảnh (Bolsinova và cộng sự 2025, nhắc trong kết quả tìm kiếm [12]). Vì vậy Elo chỉ dùng để **chọn bài**, không dùng để **chứng nhận**. Chứng nhận dùng IRT có sai số chuẩn (UPG-04).

### UPG-02: FSRS-6 với tham số theo quần thể, sau đó theo từng người ★ P1

- **Vấn đề:** hằng số chỉnh tay. Brier thua baseline đơn giản (ALG-01).
- **Thuật toán:** thay lõi stability/difficulty trong `evolve_state` bằng **FSRS-6 chuẩn** (thư viện `py-fsrs` của open-spaced-repetition, có Optimizer) [13][14]. Giữ nguyên lớp delta-mastery, `FORMAT_CONFIDENCE`, `_spacing_weight`, `SCHEDULE_ONLY_FORMATS` vì đó là quy tắc sản phẩm chứ không phải mô hình bộ nhớ. Ánh xạ outcome sang rating của FSRS: sai → Again, đúng MCQ → Hard, đúng gõ phím → Good, tự chấm → nhãn của người học (chỉ dùng cho lịch).
  Fit theo ba tầng (empirical Bayes):
  ```
  w_default  : tham số mặc định FSRS-6 (fit trên ~10k người dùng Anki)
  w_pop      : fit trên toàn bộ review LexiLingo khi N_reviews_spaced ≥ ~5k
  w_user     : chỉ khi user có ≥ 400 review (ngưỡng FSRS4Anki khuyến nghị [15]),
               shrink: w_user* = λ·w_user + (1−λ)·w_pop, λ = n/(n+n0)
  ```
  Đây là ALGORITHM_VERSION mới (`fsrs6-v6`). Các khái niệm `eval:` vẫn ở v3 (`algorithm_for`).
- **Dữ liệu:** số review cách nhau ≥ 12 giờ hiện quá ít để fit (CLAUDE.md đã ghi "không tune trên dữ liệu này"). **Hiện tại chỉ nên đổi sang w_default của FSRS-6**, vì nó đã được fit trên dữ liệu lớn và theo benchmark thì tốt hơn SM-2 với ~99.5% người dùng [15]. Bước này không cần dữ liệu của mình. Fit w_pop khi có ≥ 5k review cách nhau ≥ 12 giờ. Fit w_user khi có người đạt ≥ 400 review.
- **Cảnh báo về khác biệt miền:** tham số FSRS fit trên flashcard Anki tự chấm, còn LexiLingo chủ yếu là MCQ/gõ phím do server chấm. Vì vậy so sánh offline giữa w_default và v5 trên dữ liệu thật là bắt buộc trước khi bật.
- **Gắn vào đâu:** `learner_state.evolve_state` (thêm nhánh algorithm), bảng `learner_fsrs_params(user_id nullable, w jsonb, n, fitted_at, logloss)`, task beat `fit_fsrs_params` chạy hằng tuần. `learning_effectiveness_eval.evaluate_fsrs_calibration` đã có sẵn khung replay để so sánh.
- **Chi phí:** optimizer của py-fsrs dùng PyTorch, mất khoảng vài giây cho mỗi nghìn review. Chạy hằng tuần thì không đáng kể. **Không chạy trong ai-service** (bộ nhớ), chạy trong worker của backend.
- **Đánh giá:** offline là log-loss, RMSE(bins) như srs-benchmark, và Brier skill score so với `running_accuracy` (đã có). Online là delayed retention ≥ 7 ngày, cộng số review/ngày để cân đối khối lượng ôn với mức nhớ. Sau đó tối ưu lịch theo **SSP-MMC** (Ye và cộng sự, KDD 2022) [16] khi muốn chọn retention mục tiêu theo chi phí.
- **Rủi ro:** đổi thuật toán giữa chừng làm hỏng so sánh. Lưu version theo từng dòng (đã có) và không replay lẫn lộn.

### UPG-03: Chọn bài tập tiếp theo theo kỳ vọng lợi ích học (Birdbrain-lite) ★ P0

- **Vấn đề:** bài tập là danh sách cố định (ALG-06).
- **Thuật toán:** với mỗi slot trong phiên, chọn item i trong pool của lesson (pool = các exercise của lesson + item cùng khái niệm từ question bank) để tối đa hóa:
  ```
  score(i) = EIG(i) + β·due(i) − γ·repeat_penalty(i) + ε_TS
  p_i      = P(y=1 | θ_u, b_i)                         # từ UPG-01
  EIG(i)   = Σ_c∈concepts(i) [ p_i·Δm_c(correct) + (1−p_i)·Δm_c(incorrect) ]·(1 − R_c)
            # Δm theo evolve_state, tính trước bằng hàm thuần
  Ràng buộc vùng phát triển: chỉ chọn item có p_i ∈ [0.6, 0.9]
            (giả thuyết "desirable difficulty"; dải tối ưu cần A/B, không giả định)
  ε_TS: Thompson sampling trên tham số b_i (lấy mẫu b̃_i ~ N(b_i, σ_i²)) để khám phá item ít dữ liệu
  ```
  Bản đơn giản hơn để làm trước: **hỏi lại mọi câu sai ở cuối lesson**, dưới dạng biến thể (đảo option, đổi loại bài). Câu hỏi lại **không** tính lại evidence cho mastery (tránh tính hai lần), chỉ tính khi đúng sau ≥ 3 câu xen giữa, với `_spacing_weight` thấp.
- **Dữ liệu:** EIG chỉ cần UPG-01 (đã có prior) và `evolve_state`, nên chạy được ngay với dữ liệu nhỏ. Thompson sampling tự xử lý khởi đầu lạnh.
- **Gắn vào đâu:** `routes/learning.py` (`start` trả thứ tự, hoặc `POST /attempts/{id}/next` trả từng câu). Logic thuần đặt ở `services/session_selector.py`. Giữ bất biến "đáp án không tới client trước khi chấm" và test `test_no_answer_keys_in_learner_responses.py`. Flutter: màn lesson cần hỗ trợ câu tiếp theo động (đây là thay đổi lớn nhất).
- **Chi phí:** khoảng 20–40 item cho mỗi lần tính, vài microsecond mỗi item.
- **Đánh giá:** offline thì replay có hạn chế (không biết phản ứng với item chưa từng hiển thị), nên dùng mô phỏng theo quy tắc `--simulate` (memory model khác `evolve_state`, cùng ngân sách review). Online: A/B theo **khái niệm trong từng learner** (giống nghiên cứu hiện có) hoặc theo learner khi đủ người. Chỉ số chính là delayed retention 7 ngày và ERR_k. Guardrail là tỉ lệ hoàn thành lesson, thời lượng phiên, tỉ lệ bỏ giữa chừng.
- **Rủi ro:** làm bài khó hơn có thể giảm hoàn thành và giữ chân. Giữ dải p cao (0.75–0.9) cho người mới hoặc người có streak dưới 3 ngày.

### UPG-04: Placement và level exam dạng CAT kèm dừng tuần tự ★ P0

- **Vấn đề:** ALG-03/04: đề ngắn và không thích ứng nên sai số đo còn lớn.
- **Thuật toán:**
  ```
  Prior θ ~ N(μ0, σ0²)   (μ0 từ level hiện tại, σ0 = 1.0)
  Lặp:
    chọn item tối đa thông tin Fisher tại θ̂ (có randomesque: top-5 rồi bốc ngẫu nhiên,
      giới hạn tần suất lộ item theo Sympson–Hetter đơn giản)
    cập nhật posterior θ (EAP trên lưới 61 điểm, O(61) mỗi câu)
  Dừng khi: SE(θ) < 0.35  hoặc  P(θ > cut_L) > 0.95 / < 0.05  (SPRT/ quyết định Bayes)
            hoặc  max 25 câu (placement) / 30 câu (level exam)
  Chứng nhận L nếu P(θ > cut_L | data) ≥ 0.9
  ```
  Cut score theo từng CEFR trên thang θ được neo bằng item có nhãn CEFR đã hiệu chuẩn (UPG-01). Sau này có thể neo bằng một phiên chuẩn hóa ngắn (bookmark/Angoff) với 2–3 giáo viên.
  **Sửa ngay, chưa cần IRT:** (1) không hiện đáp án của level exam, chỉ hiện chủ đề sai; (2) không dùng lại câu đã gặp, hết câu thì báo "bank chưa đủ" thay vì `repeats`; (3) tăng section lên ≥ 10 câu hoặc gộp bằng chứng qua các lần thi bằng posterior Beta thay vì kết quả từng lần; (4) cooldown tăng dần (24 giờ, 72 giờ, 7 ngày).
- **Dữ liệu:** CAT cần bank đã hiệu chuẩn. Với ít dữ liệu, dùng b_i từ prior CEFR cộng đặc trưng văn bản (UPG-01) và a_i=1 (1PL/Rasch). Sai số mô hình được bù bằng cách yêu cầu P ≥ 0.9 và tối thiểu 12 câu. Bank mục tiêu là ≥ 60 câu/level (hiện khoảng 16, **đây là điểm nghẽn nội dung**, xem UPG-12).
- **Gắn vào đâu:** `level_exam_service.build_paper/grade` chuyển thành trạng thái từng câu (`POST /level-exam/{id}/answer` trả câu kế tiếp), `routes/proficiency.py` (placement). Cấu trúc kết quả vẫn qua `cefr_level_service.apply_level_change`.
- **Chi phí:** EAP trên lưới là O(61×n). Không đáng kể.
- **Đánh giá:** offline mô phỏng learner với θ thật biết trước (bank b_i hiện có), đo phân loại sai và số câu trung bình, so với đề 5 câu hiện tại. Online: tỉ lệ thi lại mới đậu, tương quan giữa level chứng nhận và delayed retention/tỉ lệ đúng trong 14 ngày sau khi thăng.
- **Rủi ro:** người dùng phàn nàn bài thi dài hơn. Bù lại bằng việc trung bình ít câu hơn khi người học rõ ràng mạnh hoặc yếu.

### UPG-05: Trình ghép phiên học (session composer) ★ P0

- **Vấn đề:** ôn tập (`/concepts/due`, flashcard), lesson mới, game và mistake notebook là các luồng tách rời. Người học phải tự chọn.
- **Thuật toán:** giải bài toán knapsack nhỏ theo thời lượng mục tiêu T (5/10/15 phút):
  ```
  Thành phần: due reviews (theo R ascending trong tồn đọng, giới hạn 40%),
              new items từ lesson hiện tại (UPG-03),
              mistake replays (lỗi ≤ 14 ngày, 15%),
              "stretch" item p≈0.6 (≤ 10%)
  value(item) = EIG(item)/expected_seconds(item)     # expected_seconds học từ log thời gian theo loại bài
  greedy theo value với ràng buộc tỉ lệ + xen kẽ (interleaving) khái niệm
  ```
  Giữ quy tắc: không chọn khái niệm `eval:`, không gửi đáp án.
- **Dữ liệu:** có sẵn. `expected_seconds` cần log thời gian trả lời. Nếu `QuestionAttempt` chưa có cột này thì cần thêm.
- **Gắn vào đâu:** `services/session_composer.py`, endpoint `GET /practice/session?minutes=`. Flutter `features/practice` (Practice Lab) và nút "Học tiếp" ở Home.
- **Chi phí:** không đáng kể.
- **Đánh giá:** online là phút học/ngày, D1/D7, delayed retention, tỉ lệ backlog quá hạn trên 7 ngày.
- **Rủi ro:** thấp.

### UPG-06: Knowledge tracing trên đồ thị khái niệm ★ P1 (giai đoạn đầu chưa cần học sâu)

- **Vấn đề:** mastery của từng khái niệm độc lập. Không suy luận được "yếu mạo từ thì có thể yếu danh từ đếm được". KG chỉ có khoảng 24 cạnh prerequisite.
- **Thuật toán theo bậc dữ liệu:**
  1. **Hiện tại (≤ 100 learner):** PFA/logistic có pooling (Pavlik, Cen và Koedinger 2009, Performance Factors Analysis):
     `logit p(u,i) = θ_u − b_i + Σ_c∈KC(i) (β_c + γ_c·succ_uc + ρ_c·fail_uc)`, với γ, ρ dùng chung theo **nhóm khái niệm** (grammar.tense, vocab.topic…) để chia sẻ thống kê. Fit bằng logistic hồi quy có L2, đây là mô hình nhỏ.
     Lan truyền trên KG: khi có quan sát ở c, cập nhật prior của các khái niệm hàng xóm bằng `m_nb ← m_nb + η·w_edge·Δm_c` (η nhỏ, chỉ dùng cho **chọn bài**, không ghi vào `LearnerConceptState`).
  2. **Khi ≥ 1–2 nghìn learner hoạt động và ≥ 1 triệu tương tác:** benchmark **simpleKT / AKT / SAKT** bằng pyKT [17][18][19][20]. Nghiên cứu "How deep is knowledge tracing?" cho thấy mô hình đơn giản có đặc trưng tốt thường bằng DKT [21], nên chỉ chuyển sang học sâu khi AUC offline tăng ≥ 0.02 trên tập chia theo thời gian.
- **Mở rộng KG:** sinh cạnh prerequisite ứng viên từ dữ liệu (nếu sai A thì sau đó sai B với lift > 1.5 và đủ hỗ trợ), duyệt thủ công, rồi ghi vào `kg_approved_prerequisites`.
- **Gắn vào đâu:** `services/learner_state.get_states_for_concepts` (trả thêm `predicted_p`), recommender `mastery_gap` đọc `predicted_p` thay cho mastery thô, ai-service `learner_overlay`.
- **Chi phí:** PFA fit hằng ngày dưới 1 phút. Học sâu: train offline ngoài VPS, suy luận bằng ONNX trên CPU khoảng vài ms. Nhưng **không nên đưa thêm model vào ai-service**.
- **Đánh giá:** AUC, log-loss dự đoán câu trả lời kế tiếp, chia theo thời gian và theo learner.
- **Rủi ro:** quá khớp với dữ liệu nhỏ. Bắt buộc pooling và regularization.

### UPG-07: Chọn giờ và nội dung thông báo bằng bandit ★ P1

- **Vấn đề:** ALG-18. Giờ cố định, biến thể được chấm theo độ dài.
- **Thuật toán:** theo Yancey và Settles (KDD 2020) [2]: bandit **sleeping** (chỉ các biến thể hợp lệ với ngữ cảnh mới được chọn) và **recovering** (phạt template vừa dùng gần đây, `score_a − λ·exp(−Δt/τ)`). Chọn bằng softmax hoặc Thompson sampling Beta-Bernoulli:
  ```
  reward = 1 nếu learner hoàn thành ≥1 bài trong 2h sau push (không phải chỉ mở app)
  arm    = (template, khung giờ ∈ {giờ ưa thích −1h, giờ ưa thích, giờ học trung vị 14 ngày})
  α_a, β_a theo template (pooling toàn cục), cập nhật hằng ngày
  luôn giữ holdout 10% không gửi → đo uplift thật
  ```
  Biến thể do LLM sinh ra trở thành ứng viên (arm) có prior trung tính, không còn bị "chấm điểm" theo độ dài.
- **Dữ liệu:** với khoảng vài chục learner × 1 push/ngày, tức khoảng vài trăm lượt/tháng, chỉ đủ cho **khoảng 3–5 arm** với prior chung. Đừng mở 50 biến thể. Khi ≥ 1k DAU thì có thể thêm ngữ cảnh (LinUCB [22]; hoặc Thompson sampling theo Chapelle và Li [23]).
- **Gắn vào đâu:** `nurture_service.py`, `reminder_service.py` (thêm `choose_send_slot`), bảng `notification_arm_stats`. Thay `_score_variant` trong `notification_agent/nodes.py` bằng một bộ lọc an toàn và chất lượng (đúng tiếng Việt, không spam), để việc xếp hạng cho bandit.
- **Chi phí:** không đáng kể.
- **Đánh giá:** uplift so với holdout cho tỉ lệ hoàn thành bài trong 2 giờ, D7. Guardrail: tỉ lệ tắt thông báo, gỡ app.
- **Rủi ro:** tối ưu cho "mở app" tạo ra push câu view. Reward phải là hoàn thành bài.

### UPG-08: Dự đoán churn và can thiệp dựa trên uplift ★ P1 (đặt nền ngay, mô hình sau)

- **Vấn đề:** `select_streak_risk` dựa trên luật (ngày cuối hoạt động là hôm qua). Không biết can thiệp nào thực sự giữ chân.
- **Thuật toán:**
  - Ở quy mô nhỏ: **hazard model rời rạc** (logistic theo ngày) với đặc trưng gồm số ngày từ lần học cuối, streak, xu hướng phút 7 ngày, tỉ lệ đúng gần đây (độ khó quá cao là dấu hiệu bỏ học), số review tồn đọng, đã hoàn thành onboarding hay chưa. Đây là mô hình ít tham số, fit được với vài nghìn learner-ngày.
  - Can thiệp được chọn theo **uplift** chứ không theo rủi ro: T-learner hoặc X-learner [24] (Gutierrez và Gérardy 2017) với các nhánh {không làm gì, push, tặng streak freeze, phiên 3 phút "dễ"}. Bắt buộc có **nhóm đối chứng ngẫu nhiên** từ ngày đầu tiên, nếu không thì sẽ không bao giờ học được uplift.
- **Dữ liệu:** hiện tại chưa đủ để fit uplift (cần hàng nghìn learner cho mỗi nhánh). **Việc nên làm bây giờ là ngẫu nhiên hóa và ghi log** (`intervention_assignments`), để khi đủ người thì đã có dữ liệu không thiên lệch.
- **Gắn vào đâu:** `nurture_service.py`, `tasks/streak_reminders.py`.
- **Chi phí:** không đáng kể.
- **Đánh giá:** AUC và hiệu chuẩn của hazard. Qini/AUUC cho uplift. Online là D30 retention so với holdout.
- **Rủi ro:** tặng quà cho người vốn sẽ quay lại, làm mất doanh thu gems. Uplift xử lý đúng vấn đề này.

### UPG-09: Học trọng số recommender bằng bandit, sau đó LTR ★ P2

- **Vấn đề:** ALG-08. Trọng số chỉnh tay, chưa rollout.
- **Thuật toán theo bậc:**
  1. **Bật v2 trước** (rollout 5% → 25% → 100% như audit đã đề xuất) và đạt mục tiêu p95. Chưa có traffic thì không có gì để học.
  2. **Khi < 10k impression/tháng:** contextual bandit trên **vector trọng số** (giữ nguyên tín hiệu của `scoring_v2`): mỗi arm là một bộ trọng số rời rạc (3–4 bộ), Thompson sampling, reward là `save`/`start` trong 24 giờ, trừ `skip/known`. Hoặc thêm epsilon nhỏ trong MMR. Ghi **xác suất hiển thị (propensity)** cho mọi impression.
  3. **Khi ≥ ~50k impression có nhãn:** LTR pointwise/pairwise (LightGBM LambdaMART [25]) với đặc trưng = tín hiệu hiện có + p(đúng) từ UPG-01 + EIG. Đánh giá offline bằng IPS/SNIPS nhờ propensity đã ghi ở bước 2.
- **Gắn vào đâu:** `rec_graph/scoring_v2.score_candidate` (nhận `weights` theo arm), `rec_policy.enabled`, `POST /recommendations/feedback` (đã có).
- **Chi phí:** LightGBM suy luận trên CPU cho 200 ứng viên dưới 5 ms.
- **Đánh giá:** NDCG@k offline (IPS), online CTR→start, và quan trọng hơn là **tỉ lệ item được gợi ý mà người học thật sự học và nhớ** (delayed retention trên item được gợi ý).
- **Rủi ro:** tối ưu CTR thì gợi ý toàn từ dễ. Ràng buộc quota CEFR ở backend phải giữ nguyên làm hàng rào.

### UPG-10: Chấm phát âm bằng GOP/âm vị ★ P1 (khác biệt cho thị trường Việt)

- **Vấn đề:** ALG-11. 1−WER, abstain 33%, không chẩn đoán được âm.
- **Thuật toán:**
  - Forced alignment cộng **GOP** (Witt và Young 2000 [26]): `GOP(p) = log P(p | O) − max_q log P(q | O)` trên posterior âm vị. Dùng model CTC âm vị nhẹ (họ wav2vec2/XLS-R fine-tune cho nhận dạng âm vị). Cần đánh giá RAM vì model base khoảng 95M tham số, tức khoảng 360 MB fp32 hoặc khoảng 100 MB int8. **Nên chạy trong service riêng hoặc dùng serverless/GPU theo yêu cầu**, không gộp vào ai-service hiện tại.
  - Lớp chẩn đoán L1 tiếng Việt: danh sách lỗi đã biết của người Việt (âm cuối /s/, /z/, /t/, /d/ bị nuốt; /θ/ → /t/ hoặc /th/; /ʃ/ ↔ /s/; nguyên âm dài/ngắn; trọng âm). Mỗi âm vị có GOP thấp được ánh xạ thành **một mẹo sửa bằng tiếng Việt**.
  - Hiệu chuẩn: hồi quy từ GOP lên điểm chuyên gia trên **speechocean762** (CC BY 4.0, 5.000 câu, 250 người [27]; lưu ý người nói là L1 tiếng Quan Thoại). Sau đó **thu 300–500 câu của người Việt** với 2 người chấm để kiểm định lại. Không suy rộng từ speechocean762 sang người Việt.
  - Chỉ sau khi đạt mức đồng thuận với người chấm (QWK ≥ 0.6 trên tập holdout người Việt) mới được đưa vào evidence, với trọng số thấp, theo đúng quy tắc productive grading hiện có.
- **Chi phí:** khoảng 0.3–1 s CPU cho mỗi câu 3–5 giây với model int8 trên 2 vCPU (ước lượng, cần đo). Phải đặt hàng đợi và giới hạn đồng thời.
- **Đánh giá:** Pearson/Spearman ở mức câu và âm vị so với chuyên gia, tỉ lệ abstain theo nhóm trình độ (phải giảm ở nhóm yếu, đây là nhóm cần nhất).
- **Rủi ro:** ELSA đã mạnh ở mảng này nhiều năm. Nên đi theo hướng "phát âm nằm trong lộ trình học" chứ không cạnh tranh trực diện về độ chi tiết.

### UPG-11: Hiệu chuẩn LLM khi chấm viết và nói ★ P2

- **Vấn đề:** grader ở chế độ shadow, chưa có nhãn của mình.
- **Thuật toán:** (1) lấy **nhãn người chấm** theo quy trình `productive_grade_labels.py` (đã có), tiên quyết; (2) **hiệu chuẩn bậc** (isotonic/ordinal logistic) từ điểm LLM cộng `writing_features` sang điểm người chấm; (3) **conformal prediction** cho vùng không chắc: abstain khi khoảng dự đoán 90% vượt qua ngưỡng đậu, thay cho các luật abstain thủ công; (4) chấm nhiều lần với nhiệt độ khác 0 hoặc nhiều prompt, dùng phương sai làm thước đo bất định. Lưu ý thiên lệch của LLM-as-judge (vị trí, độ dài, tự ưu ái) theo Zheng và cộng sự 2023 [28].
- **Dữ liệu:** cần 60+ nhãn để bắt đầu, khoảng 190 bài trượt theo người chấm để kiểm cổng false-pass 2%.
- **Gắn vào đâu:** ai-service `lesson_grader.py`, backend `lesson_productive_grading.py`, `productive_grade_eval.py`.
- **Chi phí:** chỉ thêm quota Groq nếu chấm nhiều lần. Áp dụng có chọn lọc cho các ca gần ngưỡng.
- **Rủi ro:** thấp nếu vẫn giữ quy tắc "không dùng làm evidence trước khi đạt chuẩn".

### UPG-12: Vòng lặp chất lượng nội dung bằng tâm trắc sau khi ra mắt ★ P1

- **Vấn đề:** cổng trước khi xuất bản tốt, nhưng sau khi ra mắt không ai đo item.
- **Thuật toán:** hằng tuần, với mỗi item có ≥ 30 câu trả lời, tính: tỉ lệ đúng (p), **tương quan point-biserial** với θ (độ phân biệt), tỉ lệ chọn từng distractor, thời gian trả lời trung vị. Gắn cờ: p > 0.97 (quá dễ), p < 0.2 (có thể sai đáp án), r_pb < 0.1 (không phân biệt), một distractor được chọn nhiều hơn đáp án ở nhóm θ cao (**dấu hiệu có hai đáp án đúng**, đúng lỗi mà judge bỏ sót). Item bị cờ vào hàng đợi duyệt của admin. Nội dung do content agent tạo được đo tỉ lệ bị cờ **theo prompt version** để so sánh các phiên bản prompt.
- **Dữ liệu:** tính được ngay khi có vài chục câu trả lời/item. Đây là thống kê mô tả, không cần mô hình lớn.
- **Gắn vào đâu:** task beat `item_quality_report`, bảng `item_stats_weekly`, trang admin. Có thể dùng thêm trong `audit_course_content.py --item-stats`.
- **Chi phí:** một truy vấn tổng hợp mỗi tuần.
- **Đánh giá:** số item bị cờ được sửa/tuần, tỉ lệ cờ theo prompt version.
- **Rủi ro:** thấp. Đây là nâng cấp rẻ nhất có lợi ích trực tiếp cho UPG-01/04.

### Bảng tổng hợp mức độ sẵn sàng theo dữ liệu

| UPG | Chạy được với dữ liệu hiện tại? | Ngưỡng để nâng bậc | Chi phí tính toán |
|---|---|---|---|
| 01 Elo/IRT | Có (có prior) | 2PL: ~200 câu trả lời/item | Rất thấp |
| 02 FSRS-6 | Chỉ w_default | w_pop: ~5k review cách ≥12h. w_user: 400 review/người | Thấp, chạy hằng tuần |
| 03 Chọn bài theo EIG | Có | — | Rất thấp |
| 04 CAT | Có, với 1PL và prior. **Bank là điểm nghẽn** | ≥ 60 item/level | Rất thấp |
| 05 Session composer | Có | — | Rất thấp |
| 06 KT | PFA có pooling | DKT/simpleKT: ~1–2k learner, ~1M tương tác | Thấp đến trung bình |
| 07 Bandit thông báo | 3–5 arm | Contextual: ~1k DAU | Rất thấp |
| 08 Churn và uplift | Chỉ ghi log ngẫu nhiên | Uplift: hàng nghìn learner/nhánh | Rất thấp |
| 09 Recsys | Bật v2 cộng bandit trọng số | LTR: ~50k impression có nhãn | Thấp |
| 10 GOP | Cần dữ liệu người Việt có nhãn | 300–500 câu có nhãn | **Cao**: service riêng |
| 11 Hiệu chuẩn LLM | Cần nhãn | 60+ nhãn, ~190 bài trượt | Quota Groq |
| 12 Item stats | Có | — | Rất thấp |

---

## 4. Chiến lược khác biệt để thắng thương mại ở Việt Nam

### 4.1. Định vị

Duolingo thắng nhờ thói quen và gamification ở quy mô toàn cầu. Hệ thống đó đã được tối ưu bằng hàng trăm A/B test (ví dụ thay đổi streak cho Day-14 +3.3% [7]). **Không thể thắng Duolingo bằng cách sao chép streak và league với vài chục người dùng.** Người học tiếng Anh ở Việt Nam có nhu cầu gắn với kết quả: IELTS/TOEIC, thi THPT, đi làm, phỏng vấn. Duolingo không định vị cho những mục tiêu này (DET cạnh tranh với IELTS). ELSA mạnh về phát âm, Prep mạnh về luyện thi IELTS/TOEIC/THPT với phòng thi AI [29][30].

**Định vị đề xuất:** *"Gia sư AI hiểu lỗi của người Việt: học mỗi ngày như game, đo tiến bộ như kỳ thi thật."* Ba trụ cột:

1. **Chẩn đoán lỗi theo L1 tiếng Việt** (không đối thủ lớn nào làm theo cách có hệ thống): taxonomy khoảng 30–50 lỗi điển hình (mạo từ a/an/the, chia động từ số ít, thì, giới từ, trật tự tính từ, âm cuối, /θ/ /ð/, trọng âm). Mỗi lỗi là một khái niệm trong KG (`concept:grammar.x`), có thẻ giải thích bằng tiếng Việt (concept cards đã có hạ tầng). Learner errors và Lexi chat được gắn nhãn vào taxonomy, sau đó session composer (UPG-05) đưa lỗi đó trở lại thành bài tập do server chấm. **Đây là vòng khép kín mà Duolingo không có.**
2. **Tiến bộ được chứng nhận và trung thực:** level exam dạng CAT (UPG-04), báo cáo "khả năng nhớ sau 7 ngày" (delayed retention) cho chính người học, ước lượng band IELTS kèm khoảng tin cậy. Lợi thế đo lường hiện có (ALG-19) có thể biến thành marketing: *"chúng tôi công bố tỉ lệ nhớ thật của học viên"*.
3. **Lexi có trí nhớ** (TRACE-CAG, learner card, overlay KG): một gia sư nhớ bạn hay sai gì và nhắc đúng lúc. Duolingo Max có Video Call với Lily [10], nhưng tập trung hội thoại, không chẩn đoán theo lỗi L1.

### 4.2. Tính năng ưu tiên (Duolingo thiếu hoặc yếu)

| Tính năng | Vì sao thắng | Dựa trên |
|---|---|---|
| "Bản đồ lỗi của bạn" (taxonomy lỗi Việt kèm tiến trình sửa) | Khác biệt rõ, dễ truyền miệng | learner_errors, KG, concept cards |
| Lộ trình IELTS gắn band mục tiêu và ngày thi | Có ngày thi thì có lý do trả tiền | ielts_service, CAT, session composer |
| Phát âm "lỗi người Việt" (âm cuối, /θ/) | Cạnh tranh với ELSA ngay trong lộ trình | UPG-10 |
| Chữa bài viết kèm trích dẫn bằng chứng (sau khi đạt chuẩn với người chấm) | Prep có, Duolingo yếu | lesson_grader, UPG-11 |
| Chế độ học nhóm/lớp (giáo viên giao bài, xem bản đồ lỗi của lớp) | Kênh B2B2C qua trung tâm và trường | admin, learner_errors |
| Báo cáo tiến bộ cho phụ huynh (nhóm học sinh) | Người trả tiền là phụ huynh | delayed retention, CEFR |

### 4.3. Giá (giả thuyết cần kiểm chứng)

Chưa kiểm chứng giá Duolingo Super/Max tại Việt Nam trong đợt này. Cần tra trên App Store/Google Play VN trước khi đặt giá. Đề xuất cấu trúc, **chưa phải con số cuối**:
- **Miễn phí:** lộ trình cốt lõi, ôn FSRS, giới hạn Lexi chat/ngày (quota Groq là chi phí biến đổi thật).
- **Plus (tháng/năm):** không giới hạn chat, bản đồ lỗi đầy đủ, phát âm, CAT không giới hạn lượt thi.
- **Gói IELTS theo kỳ (3 tháng):** lộ trình band, chấm viết/nói, thi thử. Định giá theo giá trị (rẻ hơn rất nhiều so với một khóa ở trung tâm).
- Kiểm định bằng Van Westendorp trong onboarding và A/B paywall (RevenueCat đã tích hợp, có `revenuecat_client.py`). Số liệu có ý nghĩa thống kê cần vài trăm lượt hiển thị paywall mỗi nhánh.

### 4.4. Vòng lặp tăng trưởng

1. **Chia sẻ kết quả:** "Mình vừa được chứng nhận B1 / band 6.0 dự kiến" kèm thẻ ảnh có mã giới thiệu (referral đã có, với cap hằng ngày). Chứng nhận chỉ có giá trị chia sẻ khi CAT đáng tin, nên UPG-04 là điều kiện tiên quyết cho cả tăng trưởng.
2. **Bản đồ lỗi để chia sẻ:** "Top 3 lỗi của mình". Nội dung tự lan truyền vì gây tò mò.
3. **Kênh B2B2C:** giáo viên/trung tâm dùng miễn phí bảng lớp, học sinh trở thành người dùng trả phí.
4. **SEO/nội dung:** trang công khai giải thích từng lỗi Việt hay gặp (từ concept cards đã duyệt), dẫn về app.
5. **League:** giữ nhưng chưa đầu tư thêm cho đến khi DAU đủ lớn để cohort có ý nghĩa (≥ 5 người đủ điều kiện).

### 4.5. Lộ trình theo giai đoạn

**Giai đoạn 0–3 tháng: "Đo đúng, học đúng chỗ"**
- Level exam và placement dạng CAT (UPG-04).
- UPG-12 (item stats) và UPG-01 (Elo, shadow, ghi dự đoán để đo hiệu chuẩn).
- Hỏi lại câu sai trong lesson (UPG-03 bản nhanh). UPG-05 session composer, bản 1.
- Bật RecSys v2 theo rollout 5/25/100.
- Ghi log ngẫu nhiên hóa cho can thiệp churn và có holdout thông báo (UPG-07/08, phần dữ liệu).
- Xây taxonomy lỗi Việt v1 (30 lỗi) và gắn nhãn learner errors.
- Đổi lõi stability sang FSRS-6 `w_default` **sau khi** so sánh offline với v5.
- Mở rộng bank câu hỏi lên ≥ 60 câu/level qua content agent và UPG-12.

**Giai đoạn 3–6 tháng: "Thích ứng"**
- CAT đầy đủ cho placement và level exam (1PL, sau đó 2PL khi đủ dữ liệu).
- Chọn bài theo EIG cộng Thompson sampling (UPG-03 đầy đủ), A/B trong learner.
- Bandit thông báo 3–5 arm (UPG-07). Hazard model churn.
- Lộ trình IELTS gắn band. Thu 300–500 câu phát âm người Việt có nhãn.
- Nhãn người chấm cho bài viết (60+), sau đó hiệu chuẩn (UPG-11).
- PFA có pooling cộng lan truyền KG (UPG-06 bậc 1).

**Giai đoạn 6–12 tháng: "Học từ dữ liệu"**
- Fit FSRS w_pop, rồi w_user cho người đủ review. Tối ưu retention mục tiêu theo SSP-MMC.
- GOP kèm chẩn đoán âm Việt, chạy trong service riêng (UPG-10).
- Uplift model cho can thiệp (khi đủ người). LTR cho recommender (khi đủ impression).
- Benchmark simpleKT/AKT bằng pyKT khi ≥ 1–2k learner hoạt động.
- B2B2C: bảng lớp cho giáo viên.

### 4.6. Chỉ số

**North-star:** *Số learner mỗi tuần có ít nhất một khái niệm được nhớ lại đúng sau ≥ 7 ngày* (weekly retained learners). Chỉ số này kết hợp giữ chân (quay lại) với hiệu quả học (nhớ thật), dựa trên `delayed_retention` đã có (chỉ bằng chứng do server chấm, không tính self-grade).

**Chỉ số dẫn dắt:** D1/D7/D30 retention, phút học/ngày, tỉ lệ người học có ≥ 3 phiên/tuần, tỉ lệ chuyển đổi trả phí, delayed retention (Wilson CI), Brier skill score của scheduler, ERR_k (lỗi lặp lại ở lần gặp thứ k).

**Guardrail (không được xấu đi khi tối ưu):**
- Tỉ lệ hoàn thành lesson và tỉ lệ bỏ giữa phiên (thích ứng quá khó).
- Tỉ lệ tắt thông báo hoặc gỡ app (bandit gửi quá nhiều).
- Phân loại sai của CAT trên mô phỏng, tỉ lệ đậu nhờ thi lại.
- Tỉ lệ false-pass của grader so với người chấm (≤ 2%).
- p95 độ trễ của `/recommendations` và của lesson `next`, RSS của ai-service.
- Ngân sách quota Groq/ngày (`skipped_cap`).
- Tính toàn vẹn của XP và league (không có nguồn XP mới nằm ngoài `record_daily_activity`).

### 4.7. Những điều dữ liệu nhỏ không thể chứng minh

- Với 8–50 learner, **không A/B giữa người** được cho hầu hết hiệu ứng nhỏ (một hiệu ứng D7 +3 điểm phần trăm cần cỡ hàng nghìn người mỗi nhánh). Dùng thiết kế **trong từng learner** (ngẫu nhiên hóa theo khái niệm, như nghiên cứu hiện có) cho hiệu quả học, và chấp nhận rằng các chỉ số tăng trưởng chỉ đọc được xu hướng.
- **Mô phỏng không phải bằng chứng** (quy tắc đã có trong CLAUDE.md). Mọi con số "thuật toán X tốt hơn Y" trong giai đoạn đầu phải ghi `data_source`.
- Mô hình học sâu (DKT, SAKT, LTR) sẽ quá khớp. Chỉ đưa vào khi có ngưỡng dữ liệu ở bảng §3 và khi vượt baseline đơn giản trên tập chia theo thời gian.
- Tham số FSRS mặc định fit trên Anki (tự chấm, flashcard) có thể không chuyển được sang MCQ do server chấm. Phải kiểm tra offline trước khi bật.

---

## 5. Nguồn tham khảo

Nguồn về Duolingo:
1. Settles, B. & Meeder, B. (2016). *A Trainable Spaced Repetition Model for Language Learning.* ACL. https://aclanthology.org/P16-1174/ (kèm mã và dữ liệu: https://github.com/duolingo/halflife-regression; giấy phép dữ liệu cần kiểm tra trước khi dùng cho mục đích thương mại)
2. Yancey, K. P. & Settles, B. (2020). *A Sleeping, Recovering Bandit Algorithm for Optimizing Recurring Notifications.* KDD. https://research.duolingo.com/papers/yancey.kdd20.pdf
3. Duolingo Blog: *Learning how to help you learn: Introducing Birdbrain.* https://blog.duolingo.com/learning-how-to-help-you-learn-introducing-birdbrain
4. VentureBeat (2020): *How Duolingo uses AI in every part of its app.* https://venturebeat.com/2020/08/18/how-duolingo-uses-ai-in-every-part-of-its-app/ ; Duolingo Blog: *How Duolingo experts work with AI.* https://blog.duolingo.com/how-duolingo-experts-work-with-ai
5. Duolingo Blog: *Duolingo Score.* https://blog.duolingo.com/duolingo-score/ (các bài khác nhau ghi ngưỡng B2 là 120 hoặc 129, chưa xác định bài nào mới hơn)
6. Settles, B., LaFlair, G. T. & Hagiwara, M. (2020). *Machine Learning–Driven Language Assessment.* TACL 8:247–263. https://aclanthology.org/2020.tacl-1.17
7. Duolingo Blog: *Improving the streak.* https://blog.duolingo.com/improving-the-streak ; *Duolingo streak research.* https://blog.duolingo.com/duolingo-streak-research/
8. Duolingo Blog: *How the Duolingo streak builds habit.* https://blog.duolingo.com/how-duolingo-streak-builds-habit (con số Streak Wager Day-7 +14% lấy từ kết quả tìm kiếm, chưa đọc trực tiếp trang gốc)
9. Duolingo Blog: *Duolingo Max.* https://blog.duolingo.com/duolingo-max
10. Duolingo Blog: *Video Call.* https://blog.duolingo.com/video-call ; Investor release (Android, 01/2025): https://investors.duolingo.com/news-releases/news-release-details/duolingo-launches-ai-powered-video-call-android
11. Duolingo Blog: *Duolingo technology innovations.* https://blog.duolingo.com/duolingo-technology-innovations/

Nghiên cứu thuật toán:
12. Pelánek, R. (2016). *Applications of the Elo rating system in adaptive educational systems.* Computers & Education 98. DOI 10.1016/j.compedu.2016.03.017. PDF: https://www.fi.muni.cz/~xpelanek/publications/CAE-elo.pdf ; phê bình về tính chất đo lường: https://pmc.ncbi.nlm.nih.gov/articles/PMC12784335
13. open-spaced-repetition / py-fsrs: https://github.com/open-spaced-repetition/py-fsrs
14. open-spaced-repetition / srs-benchmark: https://github.com/open-spaced-repetition/srs-benchmark ; bản tóm tắt benchmark: https://expertium.github.io/Benchmark.html
15. Hướng dẫn FSRS (ngưỡng khoảng 400 review, mặc định FSRS-6 tốt hơn SM-2 với khoảng 99.5% người dùng; nguồn thứ cấp): https://kuroahna.github.io/anki_srs_kai/guide/fsrs.html
16. Ye, J., Su, J. & Cao, Y. (2022). *A Stochastic Shortest Path Algorithm for Optimizing Spaced Repetition Scheduling.* KDD. DOI 10.1145/3534678.3539081
17. Piech, C. và cộng sự (2015). *Deep Knowledge Tracing.* NeurIPS. https://arxiv.org/abs/1506.05908
18. Pandey, S. & Karypis, G. (2019). *A Self-Attentive model for Knowledge Tracing (SAKT).* EDM. https://arxiv.org/abs/1907.06837
19. Ghosh, A., Heffernan, N. & Lan, A. (2020). *Context-Aware Attentive Knowledge Tracing (AKT).* KDD. https://arxiv.org/abs/2007.12324
20. Liu, Z. và cộng sự (2023). *simpleKT.* ICLR. https://arxiv.org/abs/2302.06881 ; pyKT (NeurIPS 2022 Datasets & Benchmarks): https://arxiv.org/abs/2206.11460
21. Khajah, M., Lindsey, R. & Mozer, M. (2016). *How Deep is Knowledge Tracing?* EDM. https://arxiv.org/abs/1604.02416
22. Li, L., Chu, W., Langford, J. & Schapire, R. (2010). *A Contextual-Bandit Approach to Personalized News Article Recommendation (LinUCB).* WWW. https://arxiv.org/abs/1003.0146
23. Chapelle, O. & Li, L. (2011). *An Empirical Evaluation of Thompson Sampling.* NeurIPS. https://papers.nips.cc/paper/4321-an-empirical-evaluation-of-thompson-sampling
24. Gutierrez, P. & Gérardy, J.-Y. (2017). *Causal Inference and Uplift Modelling: A Review of the Literature.* PMLR 67. http://proceedings.mlr.press/v67/gutierrez17a.html
25. Burges, C. (2010). *From RankNet to LambdaRank to LambdaMART: An Overview.* Microsoft Research Technical Report MSR-TR-2010-82.
26. Witt, S. M. & Young, S. J. (2000). *Phone-level pronunciation scoring and assessment for interactive language learning.* Speech Communication 30(2–3). (DOI chưa kiểm chứng trong đợt này)
27. Zhang, J. và cộng sự (2021). *speechocean762: An Open-Source Non-native English Speech Corpus for Pronunciation Assessment.* Interspeech. https://arxiv.org/abs/2104.01378 ; https://openslr.org/101/
28. Zheng, L. và cộng sự (2023). *Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena.* https://arxiv.org/abs/2306.05685

Thị trường Việt Nam:
29. VnExpress International (2025): ELSA Speak. https://e.vnexpress.net/news/tech/how-vietnamese-entrepreneur-utilizes-ai-to-teach-english-to-50-million-learners-worldwide-4849115.html
30. Prep trên Google Play: https://play.google.com/store/apps/details?id=vn.prep

Nguồn chưa kiểm chứng hoặc thứ cấp được ghi rõ ngay tại chỗ dùng. Pavlik, Cen & Koedinger (2009), *Performance Factors Analysis*, AIED, được nhắc tới nhưng không kèm URL.
