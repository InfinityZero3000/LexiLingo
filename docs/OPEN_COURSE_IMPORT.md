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
- [Everyday English 1 của OpenLearn](https://www.open.edu/openlearn/languages/everyday-english-1/content-section-overview) có gói IMS Common Cartridge. Cần xử lý manifest, tài nguyên liên kết, điều kiện phi thương mại và quyền của từng nội dung nhúng. Chưa tích hợp.
- [Grammar Gym](https://github.com/lukitun/grammar-gym) chia JSON theo chủ đề, có câu chọn đáp án và câu nhập nhiều biến thể. Chưa đưa vào vì chưa xác minh được giấy phép tái sử dụng dữ liệu.

## Vận hành

API dưới prefix hiện tại dùng GET `/admin/courses/open/catalog` với quyền đọc và POST `/admin/courses/open/{key}/import` với quyền tạo. Backend tự dựng nội dung từ bản chụp đã kiểm tra, giữ nguồn và giấy phép trong bài, gắn provenance import và needs_review. Không cần khóa AI, truy cập mạng lúc nhập hay migration. Không nhận URL hoặc tệp tùy ý trong tab này. Các tab nhập khung khóa học vẫn giữ cách hoạt động cũ.

Mỗi khóa có UUID ổn định theo key. Cùng key trả 409 nếu đã tồn tại, kể cả sau khi đổi tên. Không ghi đè chỉnh sửa. Để phát hành một phiên bản song song cần key mới. Việc cập nhật bản chụp không tự sửa khóa đã nhập.

## Tạo lại bản chụp

Chạy từ backend-service với hai repo đã clone đầy đủ. Script đọc đối tượng Git theo SHA cố định. Khi đổi phiên bản, cập nhật cả đường dẫn nguồn trong app/services/open_courses, kiểm tra lại chỉ số thẻ và rà soát diff TSV cùng giấy phép.

```sh
git clone https://github.com/sazardev/english-from-zero-to-fluent.git /tmp/english-from-zero-to-fluent
git clone https://github.com/brauliodiez/irregular-verbs-english-json.git /tmp/irregular-verbs-english-json
python scripts/prepare_open_courses.py /tmp/english-from-zero-to-fluent /tmp/irregular-verbs-english-json
python -m pytest tests/test_open_courses.py
```
