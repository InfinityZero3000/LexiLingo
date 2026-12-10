# Kế hoạch hoàn thiện Learner Knowledge Graph

Tài liệu đi kèm: [ISSUES.md](ISSUES.md) (danh sách vấn đề R1-R13 và checklist) và `docs/TRACE_CAG_PIPELINE.md` §12 (thiết kế overlay và số đo).

## 1. Mục tiêu

Biến learner KG từ "bảng trạng thái theo khái niệm cộng một bước rerank" thành thứ có thể chứng minh là làm câu trả lời tốt hơn, theo thứ tự: sửa lỗi nền, đo được, có dữ liệu đồ thị đủ dùng, rồi mới mở rộng nguồn bằng chứng.

## 2. Phạm vi và ngoài phạm vi

| Trong phạm vi | Ngoài phạm vi |
|---|---|
| Rerank overlay, gợi ý struggling, số đo `tracecag_turn_metrics` | Đổi thuật toán mastery (`delta-fsrs-v4`) hoặc hằng số FSRS: dữ liệu prod (196 observation, 8 người học) chưa đủ để chỉnh |
| Dữ liệu cạnh `prerequisite_of` | Bật `KG_MASTERY_TRAVERSAL` hoặc chuyển `TRACECAG_CONCEPT_CARD_MODE` sang `on` |
| Ablation off vs read | Thay đổi đường ghi XP, skill score hay lịch FSRS của backend |
| Recommender: chỉ ghi nhận và kiểm chứng | Học thuật toán mới cho recommender |

## 3. Các pha

### Pha 0: sửa lỗi nền (PR này, `fix/learner-kg-overlay`)

Gồm R1, R2, R3.

Tiêu chí hoàn thành:
- Test xanh: `cd ai-service && venv/bin/python -m pytest tests/test_learner_overlay.py tests/trace_cag/test_learner_kg.py tests/test_observation_spool_diagnosed_only.py -q`.
- Metric `learner_states_late` xuất hiện trong `tracecag_turn_metrics` và trong báo cáo.
- Đọc muộn bị chặn bởi ngân sách trễ của retrieval, tối đa 20 id, lỗi thì dùng prior.

### Pha 1: đo lường (R8 rồi R5)

R8 trước, vì không có nó thì không phân biệt được "overlay rỗng vì mode off" với "backend không có dòng".

1. Thêm vào `build_turn_metrics` (`ai-service/api/services/trace_cag/turn_metrics.py`): `learner_state_mode`, `learner_state_reason`, số id đã yêu cầu. Chỉ số và cờ, không có văn bản.
2. Cập nhật `scripts/report_learner_overlay_metrics.py` để tách các nguyên nhân overlay rỗng.
3. R5: ablation theo cách của `eval_concept_cards.py`: cùng trạng thái pipeline, cùng model, cùng seed, chỉ `LEARNER_STATE_MODE` khác (`off` vs `read`); learner message tổng hợp; judge mù A/B, thứ tự ngẫu nhiên và đổi chỗ, bất đồng tính là hoà; bootstrap ghép cặp.
4. Quy tắc pass đăng ký trước, như RQ6: cận dưới của (win rate read - win rate off) > -0.05.

Tiêu chí hoàn thành: báo cáo có `data_source`, cỡ mẫu, khoảng tin cậy; kết luận ghi rõ judge cùng họ model với bộ trả lời nên chỉ là bảo vệ chống thoái lùi, không phải bằng chứng dạy tốt hơn.

Điểm quyết định của owner: ngân sách Groq cho ablation (xem rủi ro) và chấp nhận quy tắc pass trước khi chạy.

### Pha 2: dữ liệu đồ thị (R4, R9)

1. R4: viết cạnh `prerequisite_of` giữa các điểm ngữ pháp thực sự được chẩn đoán, bắt đầu từ 20 concept của tập đóng thẻ khái niệm (`DIAGNOSIS_LABELS`), id dạng `concept:grammar.*`. Hiện có 24 cạnh phân biệt trong `ai-service/data/kg/*.json` và `knowledge_extended.json`.
2. Test bắt buộc: mọi đầu mút cạnh tồn tại trong KG; đồ thị `prerequisite_of` không có chu trình.
3. R9: hoặc mở rộng `canonical_concept_id` (`backend-service/app/services/concept_ids.py`) cho id chủ đề, hoặc giữ id chủ đề và `phrase:*` ngoài state. Chọn cách thứ hai nếu Pha 3 không chọn ghi seed.

Tiêu chí hoàn thành: `prereq_known` trong báo cáo metrics tăng rõ rệt trên bộ lượt benchmark; test cạnh xanh.

Điểm quyết định của owner: ai duyệt nội dung cạnh tiền đề (đây là phán đoán sư phạm, không phải kỹ thuật).

### Pha 3: bằng chứng từ chat (R6, R7) - đã quyết định

Quyết định (owner): chat không bao giờ di chuyển mastery hay lịch FSRS; gợi ý struggling phải chạy được mà không cần chúng và tự hết hạn. Đã làm trong PR `fix/learner-chat-no-mastery`. Quy tắc struggling: A = chat chẩn đoán root cause này ít nhất 2 lần trong 14 ngày (từ `learner_observation_events`, `source=chat`, `incorrect`); B = state có chấm điểm với `attempt_count >= 3`, `mastery < 0.4` và tương tác trong 14 ngày. Phương án (a) bị loại vì vẫn để chat hạ mastery của concept (chỉ thêm recency cho gợi ý), tức vẫn đưa bằng chứng chưa chấm điểm vào mastery và lịch ôn; phương án (b) bị loại vì "không thấy lỗi" không phải hồi tưởng. Bảng dưới giữ lại như lịch sử cân nhắc.

Hiện chat chỉ hạ mastery (root cause là `incorrect`, conf 0.8) và `struggling_concept` không có yếu tố thời gian.

| Phương án | Nội dung | Được | Mất |
|---|---|---|---|
| (a) Giữ một chiều, thêm recency cho gợi ý | Chỉ đếm lỗi trong N ngày; cần cột `last_error_at` hoặc đọc event gần đây | Không đưa thêm bằng chứng chưa kiểm chứng vào mastery; sửa R7 gọn | Mastery của concept chỉ-từ-chat vẫn chỉ đi xuống; cần migration cho cột mới |
| (b) Ghi nhận dùng đúng root cause ở lượt sau trong cùng phiên, confidence thấp | Một lượt không còn lỗi đó thì ghi `correct` conf thấp | Mastery hai chiều, gợi ý tự hết | Việc "không thấy lỗi" không phải là hồi tưởng được chấm điểm; có nguy cơ lặp lại lỗi của đường legacy (R3) nếu mở rộng sang seed |

Khuyến nghị tạm thời (đã bị thay bằng quyết định ở trên): làm (a) trước vì không thêm bằng chứng mới; chỉ cân nhắc (b) sau khi Pha 1 cho thấy overlay đáng đầu tư. Nếu chọn (b), R9 trở thành bắt buộc cho mọi id được ghi.

### Pha 4: recommender và vệ sinh (R10-R13)

- R10, R12: ghi vào `docs/TRACE_CAG_PIPELINE.md` §12 (sự kiện sai thứ tự, cache hit không có overlay hiện tại).
- R11: đếm số người học có hơn 100 concept quá hạn trên bản sao DB; chỉ đổi cap hoặc `attach_mastery` nếu số đó khác 0 và có ca cụ thể.
- R13: đổi default `algorithm_version` trong model; không ảnh hưởng hành vi vì `evolve_state` ghi đè.

Tiêu chí hoàn thành: không còn tài liệu nào gọi mastery là BKT; R11 có số liệu đi kèm quyết định.

## 4. Rủi ro

| Rủi ro | Tác động | Giảm thiểu |
|---|---|---|
| Đọc muộn thêm độ trễ; mặc định `LEARNER_STATE_DEADLINE_MS` là 80 ms (`ai-service/api/core/config.py:100`) | Chat chậm hơn | Một lần đọc, tối đa 20 id, bỏ qua khi ngân sách retrieval hết, lỗi thì prior; theo dõi `learner_state_ms` và `learner_states_late` |
| Quota Groq khi chạy ablation (200k token/ngày theo org, key prod dùng chung với chat) | Job hàng loạt làm đói chat thật | Chạy ngoài giờ cao điểm, dùng `--max-tokens-total` kiểu của `build_concept_cards.py`, không dùng key prod nếu có thể |
| Mẫu nhỏ: 8 người học, 196 observation, trung vị khoảng cách ôn 0 ngày | Không đủ để chỉnh hằng số hay kết luận về quên | Ablation dùng learner tổng hợp, báo cáo là kiểm tra thoái lùi; không chỉnh hằng số trên dữ liệu này |
| Judge cùng họ model với bộ trả lời | Thiên lệch | Ghi rõ trong báo cáo; đọc kết quả như bảo vệ chống thoái lùi |
| Cạnh tiền đề viết sai | Phạt nhầm candidate | Duyệt bởi người; test đầu mút và chu trình; `prereq_min_readiness` được theo dõi |
| Đổi mặc định R3 | Prod đã đặt `LEARNER_OBSERVATION_DIAGNOSED_ONLY=true` nên hành vi prod không đổi; chỉ môi trường thiếu biến (dev, test, host mới) thôi chạy đường legacy | Test legacy ghim `False` tường minh; ghi trong PR |

## 5. Cách kiểm chứng

```bash
cd ai-service
venv/bin/python -m pytest tests/test_learner_overlay.py tests/trace_cag/test_learner_kg.py -q
venv/bin/python -m pytest tests/test_observation_spool_diagnosed_only.py -q
python -m scripts.report_learner_overlay_metrics --since <date>
```

Báo cáo đọc `tracecag_turn_metrics`: tỉ lệ lượt có state, có gợi ý struggling, có đổi thứ tự evidence, có tín hiệu tiền đề, `learner_states_late`, và phân vị độ trễ. Đây là số đo quan sát: nó cho biết overlay có chạm prompt hay không, không cho biết câu trả lời có tốt hơn. Chỉ ablation của Pha 1 trả lời câu hỏi đó. Mô phỏng giá trị overlay không phải bằng chứng.
