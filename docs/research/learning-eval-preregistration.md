# Đăng ký trước: Nghiên cứu hiệu quả học tập trong-người-học (LexiLingo)

**Phiên bản:** 1.0 · **Ngày:** 2026-12-02 · **Consent:** `2026-12-v1` · **Ngân hàng câu:** `papers-v2+practice-v1` · **Thủ tục chia nhóm:** `strat-skill-pre-v2/py3.x`

Tài liệu này phải được merge **trước khi mời người tham gia đầu tiên**. Mọi thay đổi về giả thuyết, cách đo hay phân tích sau thời điểm đó phải ghi ở mục *Sửa đổi* kèm ngày và lý do. Phân tích nào không nằm trong tài liệu này thì chỉ được báo cáo là phân tích khám phá.

## 1. Câu hỏi và giả thuyết

**Câu hỏi:** Với cùng một người học, các khái niệm được luyện bằng câu hỏi gợi nhớ giãn cách (do delta-fsrs-v3 lên lịch) có tiến bộ nhiều hơn các khái niệm không được luyện trên một bài kiểm tra đẳng cấu sau 7 ngày hay không?

- **H1 (chính):** Hiệu ứng trung bình (mức tăng của khái niệm luyện − mức tăng của khái niệm đối chứng) > 0.
- **H0:** Việc luyện tập không làm thay đổi kết quả Post-test của bất kỳ khái niệm nào (null sắc nét, dùng cho kiểm định ngẫu nhiên hoá).

**Phạm vi khẳng định.** Đây là so sánh *luyện tập so với không luyện*. Nó **không** kiểm định việc lịch ôn FSRS tốt hơn một lịch ôn khác có cùng số câu. Muốn khẳng định điều đó cần một nhóm đối chứng tích cực, nằm ngoài nghiên cứu này.

## 2. Thiết kế

- **Ngẫu nhiên theo khái niệm, trong từng người học.** Có 15 khái niệm (8 ngữ pháp, 7 từ vựng, A1–B2; `ISOMORPHIC_CONCEPT_PAIRS`). Ngay khi người học nộp Pre-test, các khái niệm được chia vào nhóm *luyện* hoặc *đối chứng* bằng `stratified_assignment`.
  - Phân tầng theo kỹ năng × điểm Pre-test của khái niệm (0; 0,5; 1).
  - Mỗi tầng được xáo trộn rồi chia đôi.
  - Các khái niệm còn lẻ ra được gom lại, xáo trộn và gán xen kẽ, bắt đầu từ một nhóm chọn ngẫu nhiên. Hai nhóm chênh nhau tối đa 1 khái niệm.
  - Seed, đầu vào (kỹ năng, điểm Pre) và tên thủ tục được lưu lại. Phép chia chỉ được ghi một lần, nhờ điều kiện `assigned_at IS NULL`.
- **Đo lường.** Mỗi khái niệm có 2 câu trong mỗi đề: 1 câu trắc nghiệm 4 lựa chọn và 1 câu tự gõ (không đoán được). Pre-test và Post-test dùng các câu đẳng cấu, khác nhau. Điểm của một khái niệm ∈ {0; 0,5; 1}. Toàn bộ câu hỏi được giữ riêng: không xuất hiện ở bất kỳ chỗ nào khác trong app (`is_active=False`, đề không publish, bài thi thăng bậc loại tag `learning_eval`).
- **Can thiệp.** Từ ngày 0 đến ngày 6, chỉ khái niệm nhóm luyện được đưa ra khi đến hạn theo `next_review_at`.
  - Ngân hàng câu luyện có 4 câu mỗi khái niệm và tách biệt với đề thi. Mỗi khái niệm được luyện tối đa 6 câu.
  - Phần luyện **ngừng 24 giờ trước khi Post-test mở**.
  - Đáp án Pre-test **không hiển thị** cho đến khi làm xong Post-test.
- **Mốc thời gian.** Post-test mở ở ngày 7 và có hạn tới ngày 10. Làm sau ngày 10 vẫn được chấm, nhưng gắn cờ `late`. Một Pre-test quá hạn thì không được làm lại, và người học bị loại (`void`).
- **Tham gia.** Tự nguyện, qua màn hình đồng ý. Người học có thể rút lui bất cứ lúc nào, với hai lựa chọn: *dừng* (giữ dữ liệu cho phân tích ITT) hoặc *xoá* (xoá dữ liệu, loại khỏi phân tích).

## 3. Đối tượng và cỡ mẫu

Đối tượng là người học thật trên production. Tài khoản role `test` bị loại.

Với khoảng 8 người tham gia, cần d_z ≳ 1,1 mới đạt độ mạnh 80% (α = 0,05, hai phía). Vì vậy đây là nghiên cứu **có độ mạnh thấp**: KTC sẽ rộng, và một kết quả không có ý nghĩa thống kê **không** phải bằng chứng cho thấy luyện tập vô hiệu. Không có quy tắc dừng sớm theo kết quả. Nghiên cứu kết thúc theo mốc thời gian định trước.

## 4. Phân tích chính (`app/services/learning_eval_analysis.py`)

- **Ước lượng, cho từng người học:** mean(post − pre | khái niệm luyện) − mean(post − pre | khái niệm đối chứng). Ước lượng chính là trung bình của giá trị này trên các người học.
- **Tập phân tích:** ITT, gồm mọi người học đã được chia nhóm, có Post-test hợp lệ và không chọn xoá dữ liệu.
- **Suy luận:**
  1. p từ **kiểm định ngẫu nhiên hoá** hai phía, 5000 lần rút. Mỗi lần rút lại phép chia của từng người học bằng chính thủ tục `stratified_assignment` trên đầu vào đã lưu. Một lần rút làm rỗng một nhóm (chỉ có thể xảy ra trong phân tích độ nhạy) thì bị loại và rút lại, vì quan sát thật cũng chỉ được đưa vào phân tích khi cả hai nhóm đều có khái niệm.
  2. KTC 95% bằng bootstrap phân vị trên người học.
  3. Cỡ hiệu ứng d_z = trung bình / độ lệch chuẩn của hiệu ứng theo người học.

## 5. Phân tích độ nhạy và mô tả

1. **Bỏ các khái niệm đã đạt tối đa ở Pre-test** (điểm 1). Phép chia vẫn được rút lại trên đủ 15 khái niệm, sau đó mới lọc, để giữ đúng thủ tục đã chạy.
2. **Chỉ Post-test đúng hạn** (bỏ các bài `late`).
3. **Mô tả, không suy luận:** điểm Pre% → Post% chung (lẫn hiệu ứng làm bài lần hai), mức tăng trung bình của từng nhóm, liều luyện tập trung bình, và sơ đồ luồng người tham gia (đồng ý → chia nhóm → có Post-test; số `void`, số rút lui).

## 6. Mối đe doạ tới tính hợp lệ (biết trước)

- **Lan truyền:** luyện một khái niệm có thể giúp một khái niệm gần nó (ví dụ quá khứ đơn và hiện tại hoàn thành). Hiệu ứng này kéo ước lượng **về 0**, nên đánh giá là bảo thủ.
- **Học ngoài module:** bài học, game và chat vẫn dạy các khái niệm tương tự. Phép chia ngẫu nhiên làm điều này cân bằng giữa hai nhóm về mặt kỳ vọng, nhưng làm tăng nhiễu.
- **Từ vựng:** câu luyện dùng cùng từ đích với Post-test, vì từ đó chính là khái niệm cần học. Ngữ pháp thì dùng động từ và danh từ khác với đề (có test kiểm tra).
- **Câu trả lời luyện tập đi qua `record_exercise_results_for_user`.** Vì vậy nó cũng làm thay đổi điểm kỹ năng CEFR, và câu sai được chẩn đoán lỗi và có thể hiện trong mục *Lỗi sai*. Đây là một phần của can thiệp (phản hồi), được nêu trong màn hình đồng ý.

## 7. Cách chạy

```bash
cd backend-service
venv/bin/python3 -m scripts.seed_learning_eval_exams           # một lần trên mỗi môi trường
venv/bin/python3 -m scripts.eval_learning_outcomes --from-study --output-json study.json
```

Để **theo dõi** trong lúc nghiên cứu đang chạy, gọi `GET /api/v1/admin/learning-eval/report?include_rows=true` (quyền `analytics`). Endpoint này mặc định dùng 2000 lần rút, chỉnh được bằng tham số `draws`, và trả về số liệu tổng hợp, bảng Markdown và các dòng (người học ẩn danh × khái niệm) để phân tích lại bằng R hoặc Python. **Kết quả báo cáo trong luận văn** lấy từ script ở trên, với 5000 lần rút như mục 4.

## Sửa đổi

**14/12/2026 — lịch vận hành và theo dõi dữ liệu.** Bổ sung campaign tự nguyện
trên production theo [config](production-campaign-2026-12.json) và
[runbook](production-campaign-runbook.md): nhận người học từ 00:00 15/12 đến
00:00 22/12/2026 (UTC+7), theo dõi Post theo mốc của từng người. Kiểm tra
chỉ đọc production ngày 14/12 ghi nhận 0 enrollment và 0 attempt trước khi
chuẩn bị thay đổi. Chỉ mở sau khi triển khai và kiểm tra sẵn sàng; nếu không
kịp mốc mở, ghi thời điểm mở thực tế, không truy hồi hay tạo enrollment giả.
Tách tài khoản test/perf/staff khỏi mẫu người học. Mục tiêu vận động 30 người
đồng ý/20 hoàn thành là mục tiêu vận hành, không thay cỡ mẫu hay quy tắc dừng
theo kết quả. Telemetry chat/voice/cache/vận hành là quan sát dịch vụ riêng,
không phải kết cục chính hay bằng chứng nhân quả của can thiệp. Không thay
giả thuyết, phép chia nhóm, đề kiểm tra, mốc 7 ngày hay phân tích chính.
