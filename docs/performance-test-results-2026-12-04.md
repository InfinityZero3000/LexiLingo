# Kết quả đo tải production, 2026-12-04

Máy phát: một MacBook (IP 171.243.49.160) qua internet tới `https://api.lexilingo.me`. Kịch bản `backend-service/tests/load/locustfile_mixed_learning.py` (90 VU duyệt, 70 VU học bài, không có AI). 200 tài khoản `perf-load-*@loadtest.invalid`. Thời gian chờ nhỏ nhất của mọi request là khoảng 300 ms, đó là độ trễ mạng từ máy phát. Mọi p95 bên dưới đã gồm khoảng này.

Đây **không** phải lần giữ 30 phút × 3 trong kế hoạch: chỉ có một thang tải và một lần giữ 10 phút, không có burst, SSE, WebSocket hay kiểm tra toàn vẹn dữ liệu.

## Trước khi nâng giới hạn (cấu hình cũ, một IP)
| VU | Request | Lỗi | Nguyên nhân |
|---:|---:|---:|---|
| 25 | 511 | 39% | 429 |
| 200 | 2.871 | 99,97% | 429 (nginx và backend) |

## Sau khi nâng giới hạn (IP máy phát nằm trong allowlist tạm thời)
Thang tải, mỗi bậc 3 phút, lỗi gồm cả HTTP 409 nghiệp vụ do kịch bản cố ý trả lời sai:

| VU | Request | RPS | p50 | p95 | Lỗi khác 409 |
|---:|---:|---:|---:|---:|---:|
| 25 | 781 | 4,4 | 410 ms | | 0 |
| 50 | 1.545 | 8,6 | 410 ms | | 0 |
| 100 | 3.045 | 17,0 | 480 ms | 1,4 s | 0 |
| 150 | 4.559 | 25,4 | 460 ms | 1,2 s | 0 |
| 200 | 6.027 | 33,5 | 480 ms | 1,3 s | 653 lần 429 từ nginx |

Bậc 200 VU ở thang này bị 429 vì gateway chưa áp dụng cấu hình mới (xem bài học bên dưới).

**Giữ 200 VU trong 10 phút** (sau khi restart gateway): 20.129 request, 33,6 RPS, 0 lần 429, 2 lần 502 (0,01%), 1.463 lần 409 ở `answer`. Mọi GET: 0 lỗi, p50 520–550 ms, p95 1,3–1,5 s, p99 2,0–2,6 s. POST `complete` p95 2,5 s. Backend dùng trung bình 77% và tối đa 102% của giới hạn 1 CPU, RAM 182 MiB.

## Kết luận
- Đạt: 0 lỗi 5xx đáng kể, 0 lần 429, không có dấu hiệu RAM hay DB cạn trong 10 phút.
- Chưa đạt ngưỡng p95 ≤ 500 ms cho các lần đọc, nhưng số đo này có độ trễ mạng khoảng 300 ms. Cần đo lại từ máy phát cùng vùng với VPS để tách riêng.
- Backend chạy sát trần: 1 worker và 1 CPU, trung bình 77%. Mỗi lần mở Home gửi 34–50 request, nên tải thật có thể vượt tải mô phỏng. Bước tiếp theo là 2 worker và 2 CPU, cần kiểm tra các tác vụ nền trong `lifespan` có bị nhân đôi không.
- 1.463 lần 409 ở `answer` chưa được phân loại (có thể là câu đã trả lời hoặc hết mạng). Phải xác nhận trước khi dùng kịch bản cho phép đo độ toàn vẹn.

## Bài học vận hành
- `nginx -s reload` **không** áp dụng được thay đổi khóa của một `limit_req_zone`/`limit_conn_zone` đang tồn tại ("uses the $x key while previously it used the $y key"). Cần `docker restart lexilingo-gateway`. `deploy-one-shot.sh` chỉ reload, nên không tự làm việc này.
- Kiểm tra tiến trình đang chạy (`error.log`), không chỉ file cấu hình trên đĩa.
- Dọn dẹp: `python -m scripts.generate_perf_identities --cleanup --allow-production` trong container backend xóa các tài khoản thử.

## Sau khi chạy 2 worker và 2 CPU (PR #962), cùng bài giữ 200 VU, 10 phút
| | 1 worker, 1 CPU | 2 worker, 2 CPU |
|---|---:|---:|
| Request | 20.129 | 20.429 |
| p50 / p95 / p99 | 560 / 1.500 / 2.400 ms | 490 / 1.100 / 1.800 ms |
| `GET /courses` p95 | 1.400 ms | 1.000 ms |
| `POST /attempt/complete` p95 | 2.500 ms | 1.900 ms |
| Lỗi khác 409 | 2 (502) | 0 |
| CPU backend trung bình / tối đa | 77% / 102% (trần 100%) | 89% / 138% (trần 200%) |
| RAM backend tối đa | 182 MiB | 355 MiB |

Kết nối postgres đang mở sau bài: 49/100 (pool 2 × (25+10)). Mọi lỗi của cả hai lần (1.465 và 1.508) là HTTP 409 `OUT_OF_HEARTS`, xem bên dưới. Khoảng 300 ms của p50 là độ trễ mạng từ máy phát.

## Cảnh báo email "351 errors ... POST /learning/attempts/{id}/answer 409"
Toàn bộ 3.145 lần 409 đến từ IP máy test, 0 lần từ IP khác, trong khi người dùng thật gửi 263 câu trả lời không bị 409. 409 là `OUT_OF_HEARTS`: mỗi bài có 3 mạng và kịch bản cố tình trả lời sai, nên sau 3 câu mọi câu sau đều bị từ chối. Ứng dụng thật dừng bài khi hết mạng. Kịch bản nay dừng khi `lives_remaining` về 0. Hệ thống giám sát (nhóm 4xx vượt ngưỡng thì báo mail) hoạt động đúng thiết kế.
