# Nhập học liệu mở

Vào **Khóa học → Nhập dữ liệu → Học liệu mở**, chọn khóa rồi mở từng bài để xem câu hỏi, lựa chọn và đáp án. Kiểm tra tác giả và giấy phép MIT, sau đó chọn **Nhập dưới dạng nháp**. Dùng **Mở danh sách chương** để biên tập, duyệt từng bài và kiểm tra điều kiện xuất bản theo [chuẩn nội dung](COURSE_CONTENT_STANDARDS.md). Cấp CEFR do LexiLingo đề xuất. Hãy kiểm tra các biến thể đáp án và độ khó trước khi duyệt.

| Khóa luyện tập | CEFR gợi ý | Chương | Bài | Câu |
|---|---|---:|---:|---:|
| English irregular verbs | A2 | 2 | 30 | 290 |
| Prepositions in context | B1 | 3 | 5 | 35 |
| Conditionals and passive voice | B2 | 2 | 2 | 12 |

## Cách chuyển đổi dữ liệu

- [Irregular Verbs của Braulio Diez](https://github.com/brauliodiez/irregular-verbs-english-json/blob/72a04398e3ae45d88398aaec033a2a5c334ecf53/verbs-es.json) chứa một mảng JSON. Mỗi dòng đóng góp hai câu trắc nghiệm từ infinitive, past và participle. Bỏ bản dịch tiếng Tây Ban Nha. Các dạng trùng nhau được gộp trước khi bổ sung phương án nhiễu. Lời giải hiển thị cả ba dạng.
- [English from Zero to Fluent của Omar Flores](https://github.com/sazardev/english-from-zero-to-fluent/tree/714b2212b9ab1d95eb220eca0033d681ca7c9212/book) có chương MDX với bảng cue và answer. Chọn 47 thẻ từ các tệp 9-08, 9-07 và 9-22. Chỉ dùng dòng Completa có đúng một ký tự U+200B, thay bằng `{blank}`, bỏ gợi ý có thể lộ đáp án và bỏ thẻ Escribe lặp lại. Không chạy MDX.

## Nhập tệp bài tập từ nguồn khác

Mở **Khóa học → Nhập dữ liệu → Tệp bài tập**. Chọn một tệp UTF-8 hoặc gói IMS CC, điền tên khóa, nguồn, tác giả, quyền sử dụng và cấp CEFR. Một tệp tạo một khóa. Mỗi câu có thể sửa trực tiếp trước khi ghi.

| Đầu vào | Cách đọc và giới hạn |
|---|---|
| [CSV mẫu](../admin-service/public/course-practice.csv), TSV | Bắt buộc có cột `unit`, `lesson`, `question`, `answer`. Các cột tùy chọn gồm `options` ngăn bằng dấu gạch đứng, `explanation` và `reading`. Dùng dấu ngoặc kép cho ô chứa dấu phẩy hoặc xuống dòng. |
| JSON | Mảng đối tượng cùng trường như CSV. `options` là mảng chuỗi. Không nhận ID, trạng thái duyệt hoặc bằng chứng tự khai. |
| [Grammar Gym](https://github.com/lukitun/grammar-gym/tree/7570af57c0025310933747b1bf2cd2b7b812a657/build/topics) | Mỗi JSON là một chủ đề. Chia 10 câu mỗi bài. Đọc mc, fill, q, options, answer và why. Giữ các biến thể để biên tập và chặn nhập khi còn nhiều đáp án. Chưa xác minh giấy phép nên không đóng gói dữ liệu. |
| English from Zero to Fluent | Đọc bảng Completa trong MDX phần 9. Tiêu đề cấp 1 và 2 tạo chương và bài. Bỏ các loại thẻ khác, không chạy mã. |
| QTI 1.2 XML | Đọc câu một đáp án với 2–6 lựa chọn văn bản và một điều kiện đúng gán SCORE bằng 1 hoặc 100. Không suy đoán khóa từ thứ tự phương án. Không nhập phản hồi QTI, chấm điểm từng phần hoặc đa lựa chọn. |
| IMS CC (.imscc hoặc .zip) | Đọc imsmanifest.xml, cây chương, tài nguyên QTI nêu trên và webcontent HTML/TXT đơn giản. Mỗi tài nguyên một tệp cục bộ. Bài đọc thiếu câu hỏi sẽ bị chặn đến khi bổ sung. Từ chối media, phụ thuộc, đường dẫn ngoài, XML có DTD và kiểu tài nguyên chưa hỗ trợ. |

[Everyday English 1 của OpenLearn](https://www.open.edu/openlearn/languages/everyday-english-1/content-section-overview) cung cấp tải IMS CC nhưng có hạn chế phi thương mại và tài liệu bên thứ ba. Kiểm tra quyền riêng cho từng tài nguyên. Không đóng gói lại khóa này. Bộ đọc đã kiểm thử bằng gói mẫu tổng hợp, chưa xác minh khả năng đọc nguyên gói thực tế của OpenLearn.

### Quy trình kiểm tra

1. Bấm **Kiểm tra**. Chọn số câu báo lỗi, sửa rồi chạy lại. Câu điền từ cần đúng một `{blank}` và một đáp án. Câu chọn cần các phương án khác nhau và đúng một phương án khớp đáp án. Câu trùng trong cùng ngữ cảnh, chứa mã HTML, ký tự ẩn hoặc đáp án mâu thuẫn với câu mẫu đã biết đều bị chặn. Mỗi bài tối đa 50 câu và phải dùng nhất quán cùng đoạn đọc.
2. Khi hết lỗi, trả lời từng câu trong chế độ ẩn đáp án hoặc dán một bộ đáp án độc lập theo đúng thứ tự, mỗi dòng một đáp án. Chọn từng câu có cảnh báo để kiểm tra tên riêng, biến thể vùng miền, từ ngoài từ điển và phương án nhiễu. Nếu chưa chắc chắn, sửa và kiểm tra lại. Chuyển tab trong hộp thoại giữ phần đã làm. Đóng hộp thoại hoặc tải lại trang sẽ mất dữ liệu chưa nhập.
3. Sau khi tất cả đáp án khớp và cảnh báo được xác nhận, xác nhận quyền sử dụng và nhập nháp. Tài khoản cần quyền tạo khóa. Vẫn cần duyệt bài trước khi xuất bản. Từ điển và phép so sánh không chứng minh nghĩa của câu hoặc tính độc lập của bộ đáp án do người dùng cung cấp.

### API và kiểm thử

Ba POST dưới `/admin/courses/practice` gồm `parse` nhận multipart file, `check` nhận metadata và rows, `import` nhận course, digest, answers, acknowledged và rights. Giới hạn 5 MB đầu vào, 2 MB sau chuyển đổi và 500 câu. Gói nén tối đa 256 mục, tối đa 6 MB giải nén. Cài dependencies từ requirements.txt khi triển khai.

Máy chủ ký dữ liệu chuẩn hóa bằng HMAC, kiểm tra lại toàn bộ khi ghi và lưu mã kiểm tra, admin, nguồn, quyền sử dụng trong nội dung bài. Khóa trùng dựa trên tập câu hỏi và đoạn đọc chuẩn hóa dù đổi tiêu đề hoặc thứ tự. Lỗi bất kỳ ngăn ghi toàn bộ khóa. Tab nhập khung cũ không nhận bài tập lồng trong JSON.

Kiểm tra với bản nguồn được ghim ngày 14/12/2026, không đưa dữ liệu thử vào cơ sở dữ liệu thật.

| Nguồn | Đọc được | Câu có lỗi chặn | Câu có cảnh báo từ điển |
|---|---:|---:|---:|
| Grammar Gym, 20 JSON | 695 | 41 | 111 |
| English from Zero to Fluent, 38/42 tệp phần 9 có Completa | 2.017 | 42 | 223 |

Một câu có thể đồng thời có lỗi và cảnh báo. Bốn tệp còn lại không có thẻ đúng mẫu. Không tự loại bỏ câu lỗi để nhập phần còn lại.

## Vận hành thư viện đóng gói

API dưới prefix hiện tại dùng GET `/admin/courses/open/catalog` với quyền đọc và POST `/admin/courses/open/{key}/import` với quyền tạo. Backend tự dựng nội dung từ bản chụp đã kiểm tra, giữ nguồn và giấy phép trong bài, gắn provenance import và needs_review. Không cần khóa AI, truy cập mạng lúc nhập hay migration. Không nhận URL hoặc tệp tùy ý trong tab này. Các tab nhập khung khóa học vẫn giữ cách hoạt động cũ.

Mỗi khóa có UUID ổn định theo key. Cùng key trả 409 nếu đã tồn tại, kể cả sau khi đổi tên. Không ghi đè chỉnh sửa. Để phát hành một phiên bản song song cần key mới. Việc cập nhật bản chụp không tự sửa khóa đã nhập.

## Tạo lại bản chụp

Chạy từ backend-service với hai repo đã clone đầy đủ. Script đọc đối tượng Git theo SHA cố định. Khi đổi phiên bản, cập nhật cả đường dẫn nguồn trong app/services/open_courses, kiểm tra lại chỉ số thẻ và rà soát diff TSV cùng giấy phép.

```sh
git clone https://github.com/sazardev/english-from-zero-to-fluent.git /tmp/english-from-zero-to-fluent
git clone https://github.com/brauliodiez/irregular-verbs-english-json.git /tmp/irregular-verbs-english-json
python scripts/prepare_open_courses.py /tmp/english-from-zero-to-fluent /tmp/irregular-verbs-english-json
python -m pytest tests/test_open_courses.py tests/test_practice_import.py tests/test_cartridge.py
```
