# Đồng bộ từ vựng LexiLingo

Chạy từ thư mục gốc của repo để kiểm kê dữ liệu và xem trước kết quả nhập.

```sh
cd backend-service
python scripts/vocabulary_sources.py
python -m scripts.sync_vocabulary
```

Cần cài phụ thuộc backend, đặt DATABASE_URL và SECRET_KEY và chạy migration hiện có trên PostgreSQL. Lệnh kiểm kê đầu tiên chỉ dùng thư viện chuẩn. Lệnh thứ hai mặc định xem trước, không ghi DB hay gọi dịch vụ ngoài. Chạy từ checkout đầy đủ vì image backend không có thư mục ai-service/data. Bản thay đổi không thêm bảng.

## Vận hành

Sao lưu DB, chạy trên staging trước và kiểm tra một số từ nhiều nghĩa. Mỗi thẻ nhập được commit riêng. Dừng giữa chừng có thể chạy lại. Không có thao tác xóa hàng loạt hoặc đặt lại lịch SRS. Khi cần hoàn tác dữ liệu đã nhập, dùng bản sao lưu. Tắt worker dịch trước khi nhập nếu chưa muốn dùng hạn mức dịch.

```sh
# Nhập dữ liệu cục bộ đủ điều kiện
python -m scripts.sync_vocabulary --apply
# Tra bản ghi và IPA, xem thống kê trước khi ghi
python -m scripts.sync_vocabulary --crawl --word apple --word book --word water
# Nhập một từ mới có cấp độ do biên tập viên chọn
python -m scripts.sync_vocabulary --word photosynthesis --level C1 --crawl --apply
# Chạy dịch cho một nhóm nhỏ, cần khóa Groq
python -m scripts.sync_vocabulary --word nuance --word catalyst --apply --translate
# Mỗi đợt tra ngoài nên giới hạn tối đa 100 mục
python -m scripts.sync_vocabulary --offset 0 --limit 20 --crawl --apply
```

Đặt VOCAB_AUDIO_ENABLED=true trong môi trường backend và worker để lấy audio khi lưu nhanh và quét bổ sung 10 mục mỗi 5 phút. Mặc định tắt. Redis giữ vị trí quét và khóa chống chạy trùng. Cần chạy Redis, Celery worker và một Celery Beat. Quét nền bỏ qua cụm có khoảng trắng, gửi từ đơn đến Free Dictionary API và mã bản ghi đến Wikimedia Commons. Lệnh --crawl chủ động tra cả cụm từ. Chỉ lưu URL, IPA và thông tin ghi công. Bản ghi có thể bị chặn theo mạng hoặc thiết bị. App dùng TTS khi phát thất bại.

Đặt VOCAB_AUTO_TRANSLATE_ENABLED=true và cấp GROQ_API_KEY hoặc GROQ_API_KEYS qua cấu hình bí mật. Khởi động lại API, worker và beat. Dịch nền sẵn có xử lý từ vừa lưu, thử lại khi bị giới hạn và quét định kỳ 30 phút. Lệnh --translate gọi trực tiếp Groq, tách biệt với cờ dịch nền. Dịch vụ nhận từ, từ loại, định nghĩa và ví dụ. Nếu hết hạn mức, chạy lại sau. Có thể dùng scripts/translate_vocabulary.py cho toàn DB theo hướng dẫn trong tệp. Không dùng --all nếu cần giữ bản dịch biên tập. Tiếng Anh dùng definition, sáu nghĩa ngắn nằm trong translation và sáu định nghĩa dịch nằm trong translation.definitions. Trường ví dụ là translation.examples.

Flutter kiểm tra GET /api/v1/vocabulary/items/revision mỗi 15 giây khi đang xem thư viện. Backend lưu phiên bản trong 3 giây, dựa trên số dòng và tổng thời điểm cập nhật. Khi sửa bằng SQL ngoài ORM phải cập nhật updated_at. Đây là đồng bộ gần thời gian thực. Không có cam kết thời gian hoàn tất dịch hoặc audio. Danh sách cá nhân giữ giới hạn 100 từ, được tải lại khi phiên bản thay đổi hoặc sau khoảng 2 phút để nhận cả các từ vừa được lưu trên thiết bị khác.

## Dữ liệu và kiểm tra

Mỗi từ viết thường có một thẻ ứng viên. Tạm bỏ qua các nghĩa trùng từ gốc và các thẻ chưa xác định được từ loại. Các câu ASCII dài hơn 3 từ trong trường tiếng Việt của bộ Anki được để trống để dịch lại. Chọn nghĩa trên thẻ sẵn có trước, sau đó đối chiếu hồ sơ CEFR và từ điển. Dữ liệu tự động có thể còn sai nghĩa hoặc từ loại. Không tự gán danh từ hoặc A1 khi thiếu. Khi trùng từ và từ loại nhưng khác định nghĩa thật, giữ nguyên thẻ DB và báo conflict để tránh dịch nhầm nghĩa. Tải lại nguồn không ghi đè thay đổi do biên tập viên thực hiện. Không nhập bài tập hay câu ví dụ như mục từ riêng.

Xem ai-service/data/ATTRIBUTION.md về CEFR-J, Octanove, Anki và Wiktionary qua Kaikki. Giữ nguồn, thông tin tác giả và điều kiện chia sẻ tương tự khi phân phối. Kiểm tra quyền dùng trước khi phát hành thương mại. Tra cứu trực tuyến qua https://dictionaryapi.dev/ và https://commons.wikimedia.org/. Bản ghi dùng giấy phép riêng của từng tệp.

```sh
# Chỉ dùng PostgreSQL kiểm thử riêng có tên kết thúc bằng _test
python -m pytest tests/test_vocabulary*.py tests/test_translate_vocabulary_script.py -q
cd ../flutter-app
flutter analyze
flutter test test/features/vocabulary test/core/state/paginated_list_controller_test.dart
```

Thử mở thư viện trên máy, chuyển sang tab tất cả từ, lọc theo cấp độ rồi cập nhật một từ trên staging. Kiểm tra danh sách tự tải lại, giữ bộ lọc, chuyển ngôn ngữ và phát thử audio. Kiểm tra mất mạng và đăng xuất khi đang tải.
