# PR #1091 • Phiếu đối chiếu

## Tự rà soát source tại d88e1c2

Các nhận định dưới đây là phân tích tĩnh. Chưa có xác nhận độc lập từ Track B. Không coi CI của tài liệu là kiểm chứng trải nghiệm thiết bị.

| Giả định cần phản biện | Bằng chứng trong flutter-app/lib | Quyết định và ca phản chứng |
|---|---|---|
| Đóng onboarding là ghi danh | features/onboarding/presentation/start_learning_launcher.dart có cả onSkip và onStarted | Hủy rồi quay về không phát sách mở |
| Tăng % đồng nghĩa mở bài | features/course/presentation/providers/course_provider.dart cập nhật danh sách riêng với detail | Luyện lại tăng % mà lesson vẫn khóa thì không mở khóa |
| A1 luôn nội suy khi trở về | core/fx/values.dart cần giá trị cũ và eventId thay đổi, cây bị gỡ sẽ mất mốc | Test reload thực tế giữ và mất subtree trước khi kết luận A1 xong |
| 99,6% có thể hiển thị 100% | _ProgressPanel dùng toStringAsFixed(0) | Chốt quy tắc hiển thị trước A2, không dùng số đã làm tròn để trao thưởng |
| Mỗi lần Next tăng một bước | LearningProvider.progress tính cả câu vừa trả lời | Trả lời rồi Next chỉ tăng một lần |
| Có gem là xong Unit | LessonComplete không có cờ hoàn thành Unit riêng | Thiếu snapshot tin cậy thì hạ xuống Lesson hoặc Perfect |
| Các overlay tự xếp hàng | core/fx/milestone.dart từ chối ưu tiên thấp hoặc bằng, ưu tiên cao thu hồi lease | Kiểm tra cùng scope, không tự phát lại sau streak |
| nextTask luôn chưa xong | today_plan_models.dart trả tasks.first khi đã đủ | 5/5 không highlight nhiệm vụ đầu |
| Lưu từ đồng nghĩa lưu mọi deck | quick_save_word_sheet.dart so addedToDecks với số deck chọn | Không phát thành công toàn phần nếu một deck lỗi |
| Hết hàng nghĩa là ôn xong | mistake_notebook_page.dart lọc tại chỗ | Đổi filter hoặc xóa cuối danh sách không phát hoàn thành |

## Ma trận kiểm thử bắt buộc cho phần bị tác động

- Logic: chạy dữ liệu đầu, lặp cùng ID, đổi ID, lỗi, retry, kết quả cũ đến muộn và đổi tài khoản. Mỗi thành công chỉ có một phản hồi. Không thêm request thưởng.
- Widget: kiểm tra trước, giữa và sau chuyển động. Đổi route và dispose giữa chừng, kiểm tra không còn ticker, overlay, exception hay callback muộn. Bật giảm chuyển động từ đầu và ngay khi đang chạy.
- Giao diện: 320×568, 390×844, 568×320 và tablet. Chữ 1× và 2×, Việt và Anh, sáng và tối. Mở bàn phím, thử nhãn dài, SafeArea và thanh điều hướng. Không overflow, nhảy hàng, cắt nội dung chính hay che CTA. Nút có vùng chạm tối thiểu 48 dp. Đảm bảo trình đọc màn hình đọc trạng thái cuối một lần.
- Tương tác: chạm nhanh hai lần, cuộn khi reload, back lúc lưu, mất mạng rồi retry. Inline không chặn input. Bỏ qua celebration không kích hoạt nút phía dưới. Khi asset lỗi, tiếp tục được bằng UI tĩnh.
- Hiệu năng: cùng thiết bị 60 Hz, profile build, cùng dữ liệu. Làm nóng rồi lặp mỗi luồng 10 lần trước và sau. Ghi số frame trễ, UI và raster p95, đỉnh bộ nhớ và dung lượng. Mục tiêu mỗi luồng UI/raster dưới 16,7 ms ở p95. Nếu baseline đã vượt thì báo riêng và không làm xấu hơn. Xem lại controller/overlay còn sống sau 10 lần thoát. Không dùng số đo debug để tuyên bố đạt.
- Từ flutter-app chạy `flutter analyze`, `flutter test test/core/widgets/learning_progress_motion_test.dart`, test liên quan của từng nhánh và `flutter test` trên nhánh tích hợp. Ghi SHA, môi trường và kết quả thật. Khi CLI bị chặn, đánh dấu chờ CI, không ghi pass thay.

## Review chéo chưa thực hiện

1. A đọc diff B. Đối chiếu tác dụng phụ save, thao tác trùng, thay đổi trong host Learning và thay đổi ngoài phạm vi.
2. B đọc diff A. Đối chiếu scopeId khi đổi account/attempt, progress khi màn hình được tạo lại, tranh chấp overlay và fallback thiếu Lottie.
3. Mỗi bên ghi vào PR con theo mẫu dưới. Bất đồng cần ca tái hiện hoặc test phân biệt hai phương án. Bên phụ trách sửa, bên tìm lỗi kiểm tra lại đúng SHA. Không tự coi im lặng là đồng ý.
4. Chặn gộp nếu sai dữ liệu, crash, mất thao tác, lỗi accessibility, overflow hoặc test mới đỏ. Tối ưu trang trí chưa có bằng chứng giữ lại ở backlog. Chủ repo quyết định gộp.

| Việc / SHA | Kịch bản và thiết bị | Mong đợi / thực tế | Bằng chứng | Mức độ | Người xử lý | Kết quả kiểm tra lại |
|---|---|---|---|---|---|---|
| A1 | Quay về sau khi hoàn thành lesson | Thanh, vòng và nhãn cùng giá trị | Chờ chạy | Cần xác minh | A | Chờ B |
| B1 | Hoàn tất kế hoạch rồi refresh | Không lặp và không chọn task đầu | Chờ chạy | Cần xác minh | B | Chờ A |
