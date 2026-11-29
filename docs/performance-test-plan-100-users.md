# Kế hoạch thực nghiệm sức tải LexiLingo với 100 người dùng đồng thời

Mục tiêu là xác định bản triển khai có duy trì được **100 phiên học đang hoạt động trong 30 phút** với hành vi cụ thể bên dưới hay không. Đo từ điểm vào mà Flutter thực sự sử dụng. Báo cáo riêng khả năng phục vụ tải hỗn hợp, khả năng xử lý một đợt thao tác đồng loạt, và giới hạn của từng tuyến AI. 100 phiên hoạt động có thời gian suy nghĩ giữa các thao tác. Một đợt 100 request bắt đầu trong cùng một giây là phép thử riêng.

## Chuẩn bị

- Dùng staging với cấu hình tương đương bản cần đánh giá. Ghi commit, URL đích, đường đi qua gateway nếu có, số worker, CPU/RAM, cấu hình pool, giới hạn ứng dụng và quota/model AI. Ghi rõ các khác biệt với production để giới hạn phạm vi kết luận.
- Tạo 100 tài khoản thử độc lập, có dữ liệu học và gói sử dụng phù hợp. Dùng token riêng cho mỗi người dùng ảo, có hạn dùng đủ cho ca chạy hoặc refresh đúng hành vi của app. Lưu token ngoài repo và báo cáo. Chuẩn bị khóa học, lesson, đáp án và mẫu audio tổng hợp cố định. Reset dữ liệu lần thử bằng snapshot hoặc script seed để mỗi lần chạy có cùng điểm xuất phát.
- Chạy Locust trên máy tách biệt và lấy số liệu từ chính máy đó để phát hiện nghẽn ở bộ phát tải. Xác nhận đường dẫn, payload, số request mỗi thao tác và token bằng một trace của Flutter trước khi viết kịch bản. Kết nối browser riêng để đo thời gian từ thao tác đến màn hình hiển thị trong lúc Locust đang tạo tải.
- Dùng [Locust headless](https://docs.locust.io/en/stable/running-without-web-ui.html) và xuất CSV theo thời gian. Kịch bản [TRACE-CAG hiện có](../ai-service/tests/load/locustfile_tracecag_learner_state.py) đo chat JSON và kiểm tra cách ly tài khoản. Dùng riêng cho TRACE-CAG, rồi mở rộng kịch bản hỗn hợp để đo SSE và WebSocket theo đúng giao thức Flutter sử dụng.

## Tải cần mô phỏng

Tỷ lệ dưới đây là giả định ban đầu. Nếu có số liệu sử dụng thật, chốt cơ cấu trước khi chạy và ghi vào báo cáo.

| Số người dùng ảo | Luồng | Nhịp thao tác ban đầu |
|---:|---|---|
| 45 | Trang chủ, danh sách khóa học, roadmap, xem tiến độ | Chờ 3–10 giây giữa các thao tác |
| 35 | Mở bài, bắt đầu, trả lời 5–8 câu, hoàn thành, đọc lại tiến độ | Chờ 5–15 giây giữa các câu |
| 15 | Chat Lexi qua SSE, với nhiều lượt và lịch sử riêng từng tài khoản | Chờ 10–25 giây sau khi nhận xong một lượt |
| 5 | Luyện nói, xin ticket và kết nối WebSocket bằng mẫu audio phát theo thời gian thực | Giữ phiên 1–2 phút, có khoảng ngắt giữa lượt nói |

Phát tải theo nhóm cố định. Ghi số VU sẵn sàng, số đã thực hiện trọn luồng, RPS theo endpoint, tỷ lệ tác vụ hoàn thành, số stream/kết nối đồng thời và thời gian nghĩ thực tế. Với 100 VU, RPS có thể giảm khi hệ thống chậm. Vì vậy, chốt nhịp thao tác mục tiêu trước khi chạy 100 VU, dựa trên telemetry hoặc lần chạy tải thấp với cùng kịch bản. So sánh số thao tác hoàn thành mỗi phút ở 100 VU với nhịp mục tiêu để phát hiện throughput tụt dù số phiên vẫn đủ. Giữ tỷ lệ prompt lặp/mới ổn định giữa các lần chạy, đo cache nóng và nguội riêng.

## Trình tự chạy

| Đợt | Tải | Mục đích |
|---|---|---|
| Smoke | 1–5 VU, 5 phút | Xác nhận dữ liệu, phép đo và kiểm tra nội dung response |
| Tăng từng bậc | 10 → 25 → 50 → 75, giữ 5 phút mỗi bậc sau khi ổn định | Tìm điểm latency, lỗi hoặc hàng đợi bắt đầu tăng |
| Giữ tải | 100 VU, giữ đủ 30 phút sau khi cả 100 VU sẵn sàng | Chấm đạt theo SLO, đo cả tốc độ hoàn thành và độ ổn định |
| Đợt đồng loạt | 100 tài khoản cùng mở trang chủ hoặc cùng nộp một câu, phát trong cửa sổ 1 giây, mỗi thao tác là một đợt riêng | Đo lỗi, thời gian phản hồi và thời gian phục hồi sau burst |
| Lặp lại | 3 lần chạy tải hỗn hợp với cùng cấu hình và dữ liệu seed | Kiểm tra tính lặp lại, ghi biến động giữa các lần |

Chạy burst sau khi tải hỗn hợp đạt, có đủ quota và các chỉ số đã phục hồi. Nếu cần đo năng lực riêng, chạy backend dưới tải mà không chạy AI, sau đó tách chat SSE và voice để tìm tầng nghẽn. Có thể chạy với provider giả để tách chi phí hạ tầng, nhưng kết luận end-to-end cần lượt chạy với provider và quota tương ứng cấu hình thực. Đăng nhập email và tải trang ngay sau đăng nhập có thể đo bằng một đợt riêng. Đợt đó dùng tài khoản thử và giữ nguyên chính sách rate limit. Google/Facebook đo riêng ở browser trên staging nếu cần kết luận về các phương thức này.

## Ngưỡng đạt đề xuất

Chốt các ngưỡng trước khi đo. Tính p95 **theo từng thao tác**, kể cả khi tải hỗn hợp còn hoạt động. Ghi p99 và cỡ mẫu để đọc đúng các nhóm có ít lượt.

| Hạng mục | Ngưỡng đề xuất |
|---|---|
| Đọc khóa học, roadmap, tiến độ | p95 ≤ 500 ms |
| Bắt đầu bài, nộp câu, hoàn thành | p95 ≤ 1 giây |
| Chat Lexi | p95 ≤ 3 giây đến token nội dung đầu tiên và ≤ 15 giây đến sự kiện kết thúc hợp lệ |
| Voice | p95 ≤ 1 giây từ lúc kết nối đến khi sẵn sàng và ≤ 5 giây từ khi gửi hết câu nói đến audio phản hồi đầu tiên |
| Lỗi | < 1% mỗi luồng trong 30 phút, tính cả timeout, 5xx, 429 ngoài dự kiến, stream ngắt và lỗi nghiệp vụ |
| Toàn vẹn | 0 trường hợp lẫn dữ liệu giữa tài khoản, mất tiến độ hoặc ghi trùng khi gửi lại cùng thao tác |
| Phục hồi sau burst | Trở về p95 và độ dài hàng đợi trước burst trong vòng 2 phút |

Đo thời gian token nội dung đầu tiên, không dùng sự kiện SSE mở kết nối làm mốc. Với voice, đo từ kết thúc audio đầu vào để thời lượng mẫu không làm sai lệch kết quả. Với bài học, xác nhận bài hoàn thành và tiến độ đọc lại khớp với thao tác đã gửi. Đối chiếu 429 giữa gateway, backend và AI provider để phân biệt giới hạn lưu lượng dự kiến với lỗi của hành trình học. Dừng nếu 5xx/timeout vượt 5% trong 2 phút, có dấu hiệu mất hoặc lẫn dữ liệu, hoặc chạm ngân sách/quota thử nghiệm.

## Báo cáo và kết luận

Lưu commit, cấu hình, dữ liệu thử, CSV và biểu đồ theo thời gian. Căn timestamp và request ID giữa bộ phát tải, gateway, backend và AI. Thu p50/p95/p99, RPS, lỗi theo tầng, CPU/RAM, thời gian chờ pool Postgres, Redis/cache, độ trễ MongoDB cho phiên/lịch sử nếu có, hàng đợi AI và số kết nối đang mở. Nếu 100 VU không đạt, ghi tải cao nhất đã đạt, dấu hiệu nghẽn đầu tiên, sửa một biến rồi chạy lại cùng tải.

Chỉ kết luận **“Đạt 100 người dùng đồng thời với kịch bản này”** khi cả ba lần giữ tải đủ 30 phút, tất cả 100 tài khoản thực hiện được luồng được gán và từng luồng đạt ngưỡng. Báo kết quả burst riêng. Kết quả từ máy dev hoặc provider giả chỉ áp dụng cho cấu hình đã đo.
