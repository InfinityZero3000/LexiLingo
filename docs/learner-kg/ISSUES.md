# Learner Knowledge Graph: vấn đề hiện tại và checklist khắc phục

Tài liệu đi kèm: [PLAN.md](PLAN.md) (kế hoạch theo pha) và `docs/TRACE_CAG_PIPELINE.md` §12 (thiết kế và số đo). Thuật ngữ theo `docs/LEARNER_MODEL_GLOSSARY.md` §7 và mục "TRACE-CAG learner knowledge graph" trong `CLAUDE.md`.

## 1. Mô hình hiện tại

Learner KG là một mô hình overlay: đồ thị khái niệm dùng chung trong Kuzu (`Concept`, `Edge(relation)`, gồm `prerequisite_of`) cộng với các dòng thưa theo từng người học trong Postgres `learner_concept_states` (mastery theo delta rule + stability FSRS, thuật toán `delta-fsrs-v4`). Hai nửa chỉ gặp nhau trong từng request, qua `_load_learner_concept_overlay` (`ai-service/api/services/trace_cag/nodes_v2.py:1089`).

| Thành phần | Vị trí | Vai trò |
|---|---|---|
| Rerank candidate | `rank_with_learner_overlay` (`ai-service/api/services/learner_overlay.py:87`), gọi trong `retrieve_node` (`trace_cag/retrieve.py`) | đổi thứ tự/tập evidence qua budget |
| Gợi ý "struggling" | `struggling_concept` (`trace_cag/cache_utils.py:846`), dùng ở `trace_cag/generate.py` | thêm một câu vào prompt |
| Band của thẻ khái niệm | concept cards (`TRACECAG_CONCEPT_CARD_MODE`, mặc định `shadow`) | chọn thẻ theo mastery band |
| Duyệt đồ thị theo mastery | `KG_MASTERY_TRAVERSAL` (`ai-service/api/core/config.py:112`, mặc định `False`) | tắt |
| `/concepts/due` và recommender | `get_due_concepts_for_user` (`backend-service/app/services/learner_state.py:449`), `recommendation_service.py` -> `rec_graph/scoring.py` | lịch ôn và gợi ý bài |

Cấu hình prod (đọc từ file `.env.production` cục bộ, không track trong git; bản trên VPS chưa được kiểm tra): `LEARNER_STATE_MODE=read`, `LEARNER_OBSERVATION_DIAGNOSED_ONLY=true`, `KG_MASTERY_TRAVERSAL` không đặt (tắt). Dữ liệu prod 2026-11-29: 196 observation thật, 8 người học, khoảng cách trung vị giữa hai lần ôn một khái niệm là 0 ngày.

Kết luận trung thực: hiện tại đây là một bảng trạng thái theo khái niệm cộng với một bước rerank; tác động đo được lên chất lượng câu trả lời chưa được chứng minh (xem R5).

## 2. Bảng vấn đề

Mức độ: Cao / Trung bình / Thấp. Trạng thái: A = đã sửa trên `dev` (#1004, #1006); B = sửa trong PR này (`fix/learner-kg-overlay`); C = còn mở.

| ID | Vấn đề | Bằng chứng (file:line) | Hậu quả cụ thể | Mức độ | Trạng thái |
|---|---|---|---|---|---|
| A1 | `forgetting_risk` dùng `1-exp(-t/S)`, khác đường cong FSRS của backend | `learner_overlay.py:27` `forgetting_risk` (hằng số `:21-24`); backend `learner_state.py:158` `_retrievability` | Tại t = S, risk cũ 0.63 so với FSRS 0.10: overlay coi concept vừa ôn là sắp quên | Trung bình | A, đã sửa |
| A2 | Bảng Kuzu `Mastery` còn code ghi nhưng không ai đọc | `docs/TRACE_CAG_PIPELINE.md` §12 (DDL giữ cho `scripts/export_kuzu_mastery.py`) | Hai nguồn sự thật cho mastery, một nguồn chết | Thấp | A, đã sửa |
| A3 | `prerequisite_readiness` không tính từ tiền đề đo được | `learner_overlay.py:70` `prerequisite_readiness`; `nodes_v2.py:1089` | Số hạng -0.20 không có nghĩa | Trung bình | A, đã sửa |
| A4 | Không có số đo overlay trong turn metrics | `trace_cag/turn_metrics.py:40-46`; `scripts/report_learner_overlay_metrics.py` | Không biết overlay có chạm prompt hay không | Trung bình | A, đã sửa |
| R1 | `recent_error_signal` không bao giờ được đặt, trọng số 0.10 chết | `learner_overlay.py:44` `recent_error_signal`; đặt tại `trace_cag/retrieve.py` (vòng lặp `overlay_candidates`) | Một phần mười điểm rerank luôn bằng 0 | Trung bình | B, sửa trong PR này |
| R2 | Kết quả `kg.query_concepts` top-K và id vector-hit của `RetrievalServiceV3` không nằm trong preload nên luôn dùng prior 0.5 | `trace_cag/retrieve.py` khối `missing_ids` (cạnh `learner_states_late`); `state.py:174` | Concept người học đã yếu vẫn xếp như chưa biết | Cao | B, sửa trong PR này |
| R3 | `LEARNER_OBSERVATION_DIAGNOSED_ONLY` mặc định `False` | `ai-service/api/core/config.py:109`; rẽ nhánh `learner_observation_spool.py:695`; nhánh legacy ghi `correct` conf 0.6 tại `:622-623` | Môi trường thiếu biến chạy đường legacy: lượt không lỗi gán "đúng" cho mọi concept liên kết/seed, hỏi "what does 'nerve' mean?" làm mastery tăng và đẩy lịch ôn ra xa | Cao | B, sửa trong PR này |
| R4 | Chỉ 24 cạnh `prerequisite_of` phân biệt | `ai-service/data/kg/seed_graph.json` (15), `04_writing_phonology.json` (4), `knowledge_extended.json` (3), `01_grammar_gaps.json` (1), `02_functional_language.json` (1) | Số hạng tiền đề gần như luôn 1.0 (không phạt) | Cao | C, mở (việc dữ liệu) |
| R5 | Chưa từng chạy ablation off vs read lên chất lượng trả lời | `ai-service/scripts/eval_answer_quality.py:30` đặt cứng `LEARNER_STATE_MODE=read` và so định tuyến chủ đề; `report_learner_overlay_metrics.py` chỉ quan sát | Giá trị của overlay chưa chứng minh | Cao | C, mở |
| R6 | Bằng chứng từ chat một chiều dưới diagnosed-only | `learner_observation_spool.py:622-623` (incorrect, conf 0.8), `:695` | Chat chỉ hạ được mastery; dùng đúng không bao giờ được ghi nhận; chỉ anchor `skill:` nhận "correct" | Trung bình | B, sửa trong PR này |
| R7 | Gợi ý struggling không có yếu tố thời gian | `trace_cag/cache_utils.py:846` `struggling_concept` (`error_count >= 2` và `mastery < 0.55`); `LEARNING_RATE = 0.45` ở `backend-service/app/services/learner_state.py:44` | Xem phân tích bên dưới: với concept chỉ có từ chat, gợi ý thành vĩnh viễn sau hai lỗi | Trung bình | B, sửa trong PR này |
| R8 | Metrics không nói được vì sao overlay rỗng | `trace_cag/turn_metrics.py:40-46` (có `learner_states_found`, `learner_state_degraded`; thiếu mode, `learner_state_reason`, số id yêu cầu); `retrieve.py` gán `overlay_reordered` | `overlay_reordered=True` có thể xảy ra với 0 learner state (do `recent_error` của lượt hiện tại hoặc điểm prior) | Trung bình | C, mở |
| R9 | Hai không gian id: seed chủ đề và `phrase:*` không join được với dòng lesson/vocab | `backend-service/app/services/concept_ids.py:14-18` `_KG_PREFIXES` (chỉ `concept:vocab.word.`, `concept:grammar.`, `concept:error.`); seed `concept:vocab.social_media`, `concept:conversation.job_interview` ở `nodes_v2.py:401,404` | Thấp hiện nay vì diagnosed-only không ghi seed; trở thành vấn đề khi R6 được làm | Thấp | C, mở |
| R10 | Sự kiện đến sai thứ tự bị coi là elapsed = 0 | `backend-service/app/services/learner_state.py:621-622` (`max(observed_at, last_interacted_at)`) | Chat event áp sau một lần ghi lesson mới hơn coi như vừa ôn; thấp dưới diagnosed-only vì nhánh lapse của incorrect không dùng R | Thấp | C, ghi nhận |
| R11 | Recommender cắt 100 concept quá hạn cũ nhất; `attach_mastery` gửi mastery thô | `learner_state.py:50` `MAX_BATCH_CONCEPTS`, `:478` (`order_by next_review_at asc` + `limit`); `recommendation_service.py:146` `attach_mastery` | Concept quá hạn từ thứ 101 có `due_score` 0; mastery thô là chủ đích của v4 (quên nằm ở R(t)/due) | Thấp | C, ghi nhận, kiểm chứng trước khi đổi |
| R12 | Cache hit bỏ qua overlay | `cache_utils.py:836-840` `prompt_profile_version` cố ý không chứa epoch của learner | Hit L0/L1 trả lời được xếp hạng mà không có learner state hiện tại | Thấp | C, đánh đổi thiết kế, ghi nhận |
| R13 | Mặc định model `algorithm_version="bkt-fsrs-v2"` | `backend-service/app/models/learner_state.py:41-43` so với `ALGORITHM_VERSION = "delta-fsrs-v4"` (`services/learner_state.py:37`) | Vô hại (bị ghi đè) nhưng gây hiểu nhầm trong luận văn/bảo vệ; mastery là delta rule, không phải BKT | Thấp | C, mở |
| R14 | Gợi ý struggling làm câu trả lời bỏ khối ```fix | `trace_cag/generate.py` (hai gợi ý: trạng thái bền và cache Redis) | r5-v2 (2026-12-10, 200 lượt yếu, cùng prompt, chỉ khác gợi ý): tỉ lệ có khối ```fix là 84,5% (off) so với 79% (read); 22 lượt mất khối, 11 lượt có thêm (p = 0,08 theo kiểm định dấu); ở 22 lượt đó off thắng 19, read thắng 1. Nguyên nhân giả định: "don't call it out as a repeated failure" bị hiểu là bỏ phần sửa lỗi | Trung bình | A, PR này |

Lưu ý quy trình: checkout chính từng nằm trên nhánh tụt sau `dev`, và một phân tích làm ở đó báo A1/A2 còn mở dù #1004 đã sửa. Luôn phân tích trên `origin/dev`.

### Phân tích R7

Từ prior mặc định 0.5, hai observation chat `incorrect` ở confidence 0.8 đưa mastery 0.5 -> 0.3515 -> 0.2494 (difficulty đồng thời tăng 0.5 -> 0.5528 -> 0.6044; số chạy bằng `evolve_state` thật). Công thức là `posterior = prior + evidence * LEARNING_RATE * (target - prior)` với `evidence = confidence * (1 - 0.35 * difficulty)` (`learner_state.py:288-298`). Vì mệnh đề `mastery < 0.55` gần như luôn thoả sau lỗi đầu tiên, điều kiện thực sự chỉ còn `error_count >= 2`. `error_count` là bộ đếm tích luỹ, không phân rã, và chat không bao giờ thêm bằng chứng đúng (R6), nên với concept chỉ xuất hiện từ chat, gợi ý struggling tồn tại vĩnh viễn sau hai lỗi.

Trạng thái sau PR này (R6, R7): owner quyết định chat không bao giờ di chuyển mastery hay lịch FSRS. Backend luôn lưu `source="chat"` cho mọi observation qua route nội bộ, và `apply_observation_event` đánh dấu sự kiện chat là đã áp dụng mà không tạo/sửa `LearnerConceptState` và không tăng epoch. `get_states_for_concepts` trả thêm `chat_errors` (số lỗi chat 14 ngày và lần lỗi cuối, một SELECT có giới hạn). Gợi ý struggling đọc `chat_errors` (quy tắc A) hoặc state có chấm điểm (quy tắc B) nên tự hết hạn sau 14 ngày. Hệ quả cần biết: với người học chỉ có chat, concept không còn dòng state nên dải mastery của concept card dịch về mặc định (không còn "yếu" do chat); các dòng cũ do chat di chuyển vẫn còn trong DB cho đến khi chạy `backend-service/scripts/cleanup_chat_only_concept_states.py --write --i-understand`, việc này cần owner xác nhận.

## 3. Checklist khắc phục

### A. Đã sửa trên dev trước PR này (#1004, #1006)

- [x] A1: forgetting risk dùng cùng đường cong FSRS power law với backend. Kiểm chứng: `cd ai-service && venv/bin/python -m pytest tests/test_learner_overlay.py -q` (`test_forgetting_risk_is_one_minus_the_backend_power_law`, `test_stability_means_ninety_percent_recall_at_t_equals_s`).
- [x] A2: gỡ code ghi Kuzu `Mastery`. Kiểm chứng: `grep -rn "Mastery" ai-service/api` không còn writer.
- [x] A3: `prerequisite_readiness` tính từ tiền đề có state. Kiểm chứng: `tests/trace_cag/test_learner_kg.py::test_prerequisites_ride_the_one_batch_get_and_become_readiness`, `test_an_unmeasured_prerequisite_leaves_readiness_unset`.
- [x] A4: metrics số trong `tracecag_turn_metrics` và script báo cáo. Kiểm chứng: `test_every_new_metric_is_present_with_a_scalar_type`, `test_no_new_metric_holds_free_text`; `python -m scripts.report_learner_overlay_metrics --since <ngày>`.

### B. Sửa trong PR này (`fix/learner-kg-overlay`)

- [x] R1: `learner_overlay.recent_error_signal` = 1.0 nếu concept là root cause của lượt này, ngược lại `error_count/attempt_count` nhân độ giảm tuyến tính theo thời gian trong 14 ngày. Kiểm chứng: `tests/test_learner_overlay.py::test_recent_error_signal`, `test_recent_error_signal_treats_naive_now_as_utc`, `test_recent_error_signal_breaks_an_otherwise_equal_ranking_tie`; `tests/trace_cag/test_learner_kg.py::test_current_turn_diagnosis_sets_recent_error_signal`.
- [x] R2: một lần đọc muộn có giới hạn (tối đa 20 id `concept:` chưa nằm trong preload, bỏ qua khi ngân sách trễ của retrieval đã hết, lỗi thì dùng prior), metric `learner_states_late`; state đọc muộn chỉ dùng để xếp hạng, không ghi ngược vào graph state. Kiểm chứng: `tests/trace_cag/test_learner_kg.py::test_late_read_loads_unseen_retrieval_concepts`, `test_late_read_failure_keeps_ranking_with_prior`, `test_late_read_requests_only_twenty_unique_missing_kg_ids`, `test_late_read_skips_sparse_preloaded_concepts`, `test_late_read_skips_exhausted_budget`, `test_non_kg_vector_ids_are_never_requested`, `test_late_read_respects_mode_and_user_guards`, `test_benchmark_candidates_skip_late_read`; báo cáo có dòng "state found by late read" (`tests/test_report_learner_overlay_metrics.py`). Còn hở nhỏ: id tiền đề nguồn và đuôi expansion bị cắt ở 60 không được đọc muộn (hiếm, vì chỉ có 24 cạnh tiền đề).
- [x] R3: `LEARNER_OBSERVATION_DIAGNOSED_ONLY` mặc định `True`; test legacy ghim `False` tường minh. Kiểm chứng: `tests/test_observation_spool_diagnosed_only.py::test_flag_defaults_on`, `test_default_settings_record_no_concept_for_an_error_free_turn_with_seeds`, `test_flag_off_still_records_seeds`. Docstring của `persist_trace_observations` vẫn mô tả đường legacy là "Default"; chưa sửa vì `test_spool_module_sha_is_the_post_flag_module` ghim SHA của module, sửa kèm lần capture golden kế tiếp.

- [x] R6: chat không di chuyển mastery/FSRS (quyết định owner). Kiểm chứng: `backend-service/tests/integration/test_chat_never_moves_mastery.py` (`test_applying_a_chat_event_creates_no_state_and_no_epoch_bump`, `test_chat_event_leaves_an_existing_state_untouched`, `test_graded_observation_still_evolves_the_state`, `test_route_stores_source_chat_even_when_the_payload_claims_lesson`, `test_skill_anchor_scores_once_when_the_same_batch_is_posted_twice`, `test_chat_only_concepts_never_show_in_due_list`, `test_eval_concepts_are_unaffected_by_the_chat_rule`, `test_cleanup_script_dry_run_reports_and_write_deletes_only_chat_only_rows`); `tests/services/test_learner_state.py::test_apply_marks_a_chat_event_applied_without_touching_state_or_epoch`.
- [x] R7: `struggling_concept(states, chat_errors, roots, now)`: A = `chat_errors[c].count_14d >= 2` trong 14 ngày (đếm các lượt trước; lượt hiện tại được lưu sau khi trả lời); B = `attempt_count >= 3`, `mastery < 0.4` và `last_interacted_at` trong 14 ngày. Kiểm chứng: `tests/trace_cag/test_learner_kg.py::test_the_struggling_flag_is_the_decision_the_prompt_makes` (có ca hết hạn), `tests/trace_cag/test_cache_profile_projection.py::test_a_correction_is_reused_only_while_its_concept_hint_is_unchanged`, `test_a_cached_struggling_hint_is_not_reused_once_its_chat_window_has_expired`, `tests/trace_cag/test_generate_node.py::test_two_chat_errors_in_the_window_fire_the_hint_and_it_expires`, `tests/test_learner_overlay.py::test_recent_error_signal_reads_chat_errors`, `tests/test_learner_state_client.py::test_batch_get_tolerates_a_missing_or_malformed_chat_errors`.

### C. Còn mở

- [ ] R4: viết cạnh `prerequisite_of` giữa các điểm ngữ pháp thực sự được chẩn đoán, bắt đầu từ 20 concept của `DIAGNOSIS_LABELS`. Kiểm chứng: test mọi đầu mút cạnh tồn tại trong KG và đồ thị không có chu trình; `prereq_known` trong báo cáo metrics tăng so với trước.
- [ ] R5: chạy ablation `LEARNER_STATE_MODE=off` vs `read` bằng judge mù A/B theo `eval_concept_cards.py`, quy tắc pass đăng ký trước. Kiểm chứng: báo cáo có khoảng tin cậy bootstrap và ghi rõ judge cùng họ model với bộ trả lời.

- [ ] R8: thêm `learner_state_reason`, số id yêu cầu và mode vào `build_turn_metrics`. Kiểm chứng: `test_every_new_metric_is_present_with_a_scalar_type` và `test_no_new_metric_holds_free_text` bao trường mới; script báo cáo tách được "mode off" khỏi "backend rỗng".
- [ ] R9: mở rộng `canonical_concept_id` hoặc giữ id chủ đề ngoài state. Kiểm chứng: test round-trip id KG -> id ngắn -> id KG cho mọi tiền tố seed.
- [ ] R10: ghi nhận trong docs rằng sự kiện sai thứ tự coi elapsed = 0; cân nhắc kẹp ngược. Kiểm chứng: test backend với chat event cũ hơn `last_interacted_at`.
- [ ] R11: kiểm chứng bằng dữ liệu thật (số học viên có hơn 100 concept quá hạn) trước khi đổi cap hoặc cách gửi mastery. Kiểm chứng: truy vấn đếm trên bản sao DB.
- [ ] R12: ghi nhận đánh đổi trong `TRACE_CAG_PIPELINE.md` §12.3; không đổi code.
- [ ] R13: đổi default model sang chuỗi trung tính hoặc `delta-fsrs-v4` (cần migration/kiểm tra import vòng). Kiểm chứng: `pytest backend-service/tests -k learner_state`.
- [x] R14: gợi ý nói rõ phải sửa lỗi của lượt này như thường lệ, gồm khối fix, và ví dụ củng cố chỉ là phần thêm bằng chữ thường. Đo bằng regex trên đúng 200 lượt của r5-v2 (`model-development/benchmark/learner_overlay_fix_rate.py`, ~1 lần gọi mỗi lượt, 0 judge): khối ```fix 84,5% (off) / 79% (read cũ) / **99% (read mới)**; mất khối so với off 22 -> 2, có thêm 11 -> 31. Chưa đo chất lượng: 99% cao hơn off, nên cần judge off so với read mới (~280k token) trước khi coi là cải thiện. Kiểm chứng: `tests/trace_cag/test_generate_node.py::test_a_struggling_hint_never_replaces_the_correction_or_its_fix_block`.
