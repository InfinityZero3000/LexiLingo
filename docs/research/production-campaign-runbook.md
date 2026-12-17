# Campaign production tháng 12/2026

Mục tiêu: thu dữ liệu người học tự nguyện trước–sau 7 ngày và quan sát chat,
voice, cache, vận hành trên production. Không tạo học viên giả, không chạy load
test vào mẫu quan sát. Giả thuyết và phân tích chính giữ theo
[đăng ký trước](learning-eval-preregistration.md).

## Lịch cố định (giờ Việt Nam, UTC+7)

- Mở đăng ký trong app: **00:00 ngày 15/12/2026**.
- Đóng đăng ký và không bắt đầu Pre-test mới: **00:00 ngày 22/12/2026**.
- Mỗi người: Pre → luyện trong 6 ngày đầu → nghỉ luyện 24 giờ → Post mở sau
  đúng 7 × 24 giờ, hết hạn đúng 10 × 24 giờ từ lúc nộp Pre.
- Bài Pre đã bắt đầu được nộp trong giới hạn 45 phút + 60 giây grace, kể cả
  khi vừa đóng đăng ký. Do đó hạn Post đúng giờ cuối cùng có thể tới
  **00:46 ngày 01/01/2027**.
- Kết thúc cửa sổ quan sát: **01:00 ngày 01/01/2027**. Snapshot `--final`
  dùng 5000 lần rút như đăng ký trước. Post muộn sau cửa sổ này được phân
  tích bổ sung có ghi mốc trích xuất; không ghi đè báo cáo đã chốt.

Mục tiêu vận động: 30 người đồng ý, 20 hoàn thành; 8 hoàn thành là mức pilot
tham khảo, không phải bảo đảm lực thống kê. Không dừng hay kéo dài vì p-value.
Hệ thống không thể bảo đảm có đủ người tự nguyện. Theo dõi thiếu mẫu mỗi ngày;
báo cáo tỷ lệ rơi rụng và khoảng tin cậy, không tạo dữ liệu để lấp chỗ trống.

## Điều kiện mở

1. Merge thiết kế và triển khai qua CI/CD hiện có trước khi tuyển người.
   Không thay code trực tiếp trong container đang chạy hoặc xây image trên VPS.
2. Seed đề idempotent trên production: `docker exec lexilingo-backend-service
   python -m scripts.seed_learning_eval_exams`. Đề nghiên cứu không publish
   vào kho bài học. Không sửa ngân hàng câu/thuật toán giữa campaign.
3. Đặt ba biến sau trong `.env.production` mà compose đang nạp (xác minh
   `env_file` của bản deploy thực tế), rồi recreate backend, worker và beat
   bằng quy trình production, giữ nguyên database/volumes:

   ```dotenv
   LEARNING_EVAL_CAMPAIGN_ID=lexilingo-prod-2026-12
   LEARNING_EVAL_ENROLLMENT_OPENS_AT=2026-12-14T17:00:00+00:00
   LEARNING_EVAL_ENROLLMENT_CLOSES_AT=2026-12-21T17:00:00+00:00
   ```

4. AI phải có `ENVIRONMENT=production`. Xác minh bản image có telemetry mới,
   MongoDB ghi được và Prometheus scrape backend/AI. Probe/smoke dùng
   `X-Request-ID: perf-campaign-smoke-...`; tuyệt đối không tính probe là người học.
5. CLI snapshot phải báo `papers_ready=true`, production, đúng campaign và
   không có lỗi thu thập. Kiểm tra widget lời mời với tài khoản người học trên
   Home khi cửa sổ mở. Không tự đồng ý thay người dùng.

Tài khoản test/perf bị loại. Telemetry chỉ tính tài khoản active có role `user`
và actor được xác thực, đối chiếu với PostgreSQL ở lúc xuất. Điều này xác nhận
tài khoản học viên, không chứng minh có người thật phía sau mọi request. Người
dùng quản trị, actor không rõ, môi trường thiếu nhãn được đếm riêng. Nghiên cứu
học tập theo tài khoản đồng ý; số liệu dịch vụ là toàn bộ tài khoản học viên đủ
điều kiện, không tự nhận là cùng cohort nghiên cứu.

## Thu thập tự động

Chạy trên Docker host bên trong LXD production, sau deploy:

```bash
cd /opt/lexilingo
python3 scripts/research_campaign.py --config docs/research/production-campaign-2026-12.json
cp deploy/systemd/lexilingo-research-campaign.service deploy/systemd/lexilingo-research-campaign.timer deploy/systemd/lexilingo-research-operations.service deploy/systemd/lexilingo-research-operations.timer deploy/systemd/lexilingo-research-final.service deploy/systemd/lexilingo-research-final.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now lexilingo-research-campaign.timer lexilingo-research-operations.timer lexilingo-research-final.timer
systemctl start lexilingo-research-campaign.service lexilingo-research-operations.service
```

Hourly: dữ liệu tích lũy từ lúc mở campaign, phân tích funnel/retention, chat,
voice/cache và Prometheus. Mỗi 5 phút: CPU/RAM/container restart/connections.
Trước lúc mở chỉ kiểm tra đề và ghi vận hành; không nhận người sớm.
Sau observation_end timer không thu thêm; timer chốt gọi `--final` lúc
01:05 ngày 01/01/2027 (UTC+7), có thể gọi lại thủ công để kiểm tra.

Artifact `/var/lib/lexilingo/research/lexilingo-prod-2026-12/` có thư mục
`campaign/` và `operations/`, snapshot JSON mode 0600, checksum SHA-256 và
`latest.json`. Lỗi truy vấn khiến service exit khác 0 và có
`collection_errors`, không biến dữ liệu mất thành không có lỗi. Không lưu
token, email, user ID, transcript hay audio. Các dòng concept của phân tích
cuối chỉ dùng mã giả danh của nghiên cứu. Mongo telemetry TTL 90 ngày; dữ liệu
gốc Mongo/PostgreSQL nằm trong backup production hiện có, cần kiểm tra backup
đúng lịch và sao chép artifact + manifest vào nơi lưu báo cáo được kiểm soát.

## Kiểm tra hằng ngày

```bash
systemctl list-timers 'lexilingo-research-*'
systemctl --failed
journalctl -u lexilingo-research-campaign.service -n 10 --no-pager
python3 -m json.tool /var/lib/lexilingo/research/lexilingo-prod-2026-12/campaign/latest.json
```

- `collection_status=ok`; snapshot không cũ hơn 2 giờ, operations không cũ
  hơn 15 phút. Nếu fail, sửa và thu bù từ Mongo trong TTL; không nội suy.
- `papers_ready=true`; đúng ngày và campaign, real-account exclusion nhất quán.
- Funnel: đồng ý → chia nhóm → có Post; số rút lui, void, chưa tới hạn và
  thiếu kết quả. Retention mỗi ngày có mẫu số người đã tới mốc đó.
- Người đã vào ngày 7–10 chưa làm Post: luồng nhắc hiện có chỉ ngày 7 và 9,
  có dedupe, loại người rút lui. Việc gửi nhắc ra ngoài chỉ bật khi chủ dự án
  cho phép; campaign collector không gửi push/email hay gọi dịch vụ gửi tin.
- Chat/voice có đủ event? `0` lượt là chưa có quan sát, không phải pass SLO.
  `unclassified` nhiều cần kiểm tra actor binding, không tự đổi nhãn organic.
- Writer dropped/write_failed phải hiện cùng báo cáo; số đếm là tích lũy mỗi
  process, không suy ra tỷ lệ mất chính xác và không chứng minh zero crash loss.
- Ghi image digest/restart và thay đổi model/config khi vận hành; phân tích
  theo giai đoạn nếu có thay đổi, không trộn rồi coi là một cấu hình.

## Chỉ số báo cáo

| Nhóm | Quan sát và mẫu số |
|---|---|
| Học tập | Chênh lệch mức tăng luyện − đối chứng theo người; CI/p/d_z; Pre/Post chỉ mô tả; báo thiếu mẫu và dropout |
| Chat | HTTP ingress gồm lỗi/quota/hủy, TTFT/first chunk/latency p50/p95/p99 trên lượt thành công; luôn kèm n |
| Voice | STT segment finalization, speech-end→final khi có VAD; STT-final-dequeued→LLM token/PCM gửi; chia lỗi/busy/quota/hủy |
| Cache | Hit/(hit+miss) khi nhãn đã biết; unknown riêng; độ trễ hit/miss là tương quan quan sát |
| Vận hành | CPU/RAM/restart/connections mỗi 5 phút; Prometheus up/rate/5xx và mốc image |
| Token/chi phí | Token provider thực trả + coverage; thiếu usage thì unknown. Chưa có bảng giá versioned thì không tự suy ra tiền |

Server-send không phải thời gian client nhận/phát. Chưa đo microphone-end→loa
phát trên trình duyệt; trình bày rõ giới hạn này. Không cộng số chat turn vào
HTTP request vì chúng là hai lớp đo cùng một hoạt động. Không dùng tổng 200 VU
backend trước đây để khẳng định năng lực AI/voice hiện tại.

Ngưỡng kiểm tra kỹ thuật tham khảo: HTTP service 5xx < 1%, chat first chunk
p95 < 4s. Đây là mục tiêu vận hành, không là kết quả và không phải điều kiện
loại người học. Voice chưa chốt SLO tới khi có mẫu; báo số đo thực kèm n.

## Chốt và tái lập

```bash
python3 scripts/research_campaign.py --config docs/research/production-campaign-2026-12.json --final
```

Kiểm tra `analysis_stage=followup_complete`; nếu chạy sớm phải ghi provisional.
Lưu JSON/manifest, commit của thiết kế, config, image digest, thời điểm trích
xuất và test results. Không sửa giả thuyết sau khi thấy kết quả. Kiểm tra thiếu
dữ liệu trước khi đưa con số vào slide. Muốn kết luận về human-rated CEFR,
chất lượng sửa lỗi hay tính ưu việt của thuật toán khác cần nghiên cứu riêng.
