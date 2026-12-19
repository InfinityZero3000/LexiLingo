# LexiLingo • Kế hoạch chuyển động ngoài game

PR tích hợp [#1091](https://github.com/InfinityZero3000/LexiLingo/pull/1091) vào dev. Đối chiếu tại d88e1c2. [Quy ước](ANIMATION_CONTRACT.md) · [Phân công](TASK_OWNERSHIP.md) · [Biên bản tự rà soát và kiểm thử](REVIEW.md).

**Trạng thái** A1 đã có code và widget test, chờ xác minh trên Flutter. A2–A5 và B1–B4 bên dưới là kế hoạch. Chỉ đánh dấu hoàn tất sau khi có bằng chứng ở PR con. Không phụ thuộc PR #1089. Đường dẫn tính từ flutter-app/lib.

## 1. Phạm vi và tiêu chí lựa chọn

| Luồng | Vấn đề cần giải quyết | Dấu hiệu đạt |
|---|---|---|
| Course → Lesson → Roadmap | Người học khó thấy mình vừa tiến được bao xa | Nhận ra bài vừa xong và bài tiếp theo, không mất vị trí |
| Trả lời → kết quả | Phân biệt xác nhận, đang lưu và lưu lỗi | Tiếp tục ngay, không chúc mừng sai |
| Lưu từ → ôn → thành thạo | Nhiều kết quả lưu khác nhau | Một phản hồi đúng với kết quả, giữ nguyên lịch ôn |
| Kế hoạch ngày → sổ lỗi | Chuyển trạng thái làm thay đổi danh sách | Số liệu khớp hàng hiển thị và bộ lọc |
| Home, Profile, Achievement | Có sẵn nhiều chuyển động | Chỉ sửa khi tái hiện được phát lặp, chồng lớp hoặc giật |

Loại khỏi phạm vi thay đổi API, DB, XP, SRS, quyền mở khóa, điều hướng chính, game và shop. Không thêm thư viện. Mỗi tín hiệu phải giải thích một thay đổi có thật. Khi thiếu dữ liệu, ưu tiên trạng thái tĩnh.

## 2. Course • A1, A2, A4

**2.1 Đăng ký.** StartLearningLauncher.open có thể kết thúc do bỏ qua. onStarted chuyển route bằng pushReplacement. Không coi việc Future hoàn tất là đã đăng ký. Đối chiếu người dùng, courseId và trạng thái chưa đăng ký → đã đăng ký đã xác nhận. Nếu phân biệt được đăng ký mới, hiện sách mở một lần ở màn đích sau layout. Nếu chỉ biết đã bắt đầu học, bỏ màn chúc mừng. Không trì hoãn điều hướng. Trường hợp cần sửa onboarding phải được review phạm vi trước.

**2.2 Quay lại sau bài học.** CourseDetailScreen dùng ReloadOnReturn. Giữ ảnh chụp trạng thái cuối có dữ liệu theo courseId và lessonId trước khi đi học. applyCourseProgress cập nhật danh sách, không đủ để kết luận bài đã mở. Sau khi detail tải xong, so hai trạng thái cùng tài khoản và khóa. Bỏ kết quả cũ, lỗi, null và lần tải đầu. Không gọi thêm refresh từ build. Nếu mất cây widget trong loading, giữ giá trị cuối trong State màn hình, không dùng biến toàn cục.

**2.3 Phản hồi.** Dấu tích chỉ khi false → true. Nếu có đúng một bài vừa mở và dữ liệu khớp, dùng chuỗi ở mục 4. Nhiều thay đổi do đồng bộ thì cập nhật tĩnh, không phát hàng loạt. Chọn một nơi phát mở khóa đang hiển thị, không phát lại ở cả detail lẫn roadmap.

**2.4 A1.** _ProgressPanel nhận phần trăm, chia 100 đúng một lần. LearningProgressMotion đồng bộ vòng, thanh và hai nhãn. Course list dùng khóa courseId, không dùng index. Chỉ thử Hero nếu một route có duy nhất một ảnh nguồn và đích, ảnh lỗi có placeholder cùng kích thước. Hoãn Hero và hiệu ứng nhấn nếu trùng phản hồi Material. Kiểm tra course xuất hiện ở nhiều danh sách, đổi bộ lọc, quay lại sau khi học và mốc 99,6% chưa hoàn tất. Không suy luận hoàn tất từ chữ đã làm tròn.

## 3. Learning Session • A1, A3, A4

- A1 dùng LearningProvider.progress đã chuẩn hóa. Trả lời câu hiện tại tăng tiến độ, bấm Next cùng giá trị không tăng lần hai. Đổi attempt hoặc lesson thì thay scope. Kiểm tra totalExercises bằng 0 và tiếp tục bài dở.
- A3 tại learning_session_screen.dart, bắt cạnh chưa trả lời → đã trả lời cùng nhánh âm thanh. Khóa theo attempt và lần làm câu, bỏ kết quả đến muộn. Khi chưa có verdict thì không rung sai. Đúng dùng dấu tích 200 ms, sai nudge nhỏ 150 ms tại vùng đáp án. Không đổi chiều cao, không rung cả màn hình, không di chuyển nút Next. Không thêm haptic nếu widget con đã phát.
- Tim dùng chênh lệch livesRemaining đã xác nhận. Giảm thì làm mờ đúng tim vừa mất, tăng thì nhấn nhẹ tim mới. Không phát khi khởi tạo, đồng bộ lại hay đã có overlay hồi tim. Giữ AnimatedSwitcher đang có. Đổi câu chỉ fade nội dung không nhập liệu, không giữ hai TextField hay hai audio player cùng lúc.
- Combo tùy chọn sau A3. Tính theo chuỗi đáp án đã xác nhận trong cùng attempt. Mỗi câu chỉ tính một lần, sai đặt lại, thiếu lịch sử thì không đoán chuỗi. Mốc 5 và 10 thay hiệu ứng đúng. Câu cuối ưu tiên kết quả. Không ghi XP.
- A4 chỉ nhận lessonResult đúng attempt, đã lưu và passed. Đang lưu, lỗi, retry hoặc thất bại giữ UI và nút xử lý hiện tại. Chọn đúng một kết quả theo bảng dưới, dùng FxCelebrationStage hiện có và khóa attemptId:complete. Giữ kiểm tra mounted, PageStorage và _recordedAttempt. Không gọi lại updateStreak khi animation xong.

| Ưu tiên | Bằng chứng tối thiểu | Khi thiếu |
|---|---|---|
| Course | Tiến độ thật cùng khóa từ dưới 100 lên 100 và xác nhận hoàn tất | Xét Unit |
| Unit | Cùng unit từ còn bài bắt buộc sang hoàn tất theo dữ liệu tin cậy | Xét Perfect, không lấy unitGemsAwarded làm cờ |
| Perfect | totalQuestions > 0, correctAnswers bằng tổng, wrongAnswers bằng 0 | Lesson |
| Lesson | Kết quả đạt, đúng attempt | Không phát nếu chưa xác nhận |

Không chờ mạng lần hai để nâng cấp celebration. Nếu chỉ có lesson lúc hiển thị thì giữ lựa chọn ấy. Gặp streak hoặc achievement ưu tiên cao hơn thì dừng phần trang trí, giữ kết quả và nút tiếp tục.

## 4. Learning Roadmap • A2

Trong learning_roadmap_screen.dart tách hiệu ứng vào trang và thay đổi tiến độ. Giữ một lần vào trang, bỏ delay khi reduced motion. Không phát lại cả đường khi scroll hoặc reload. Chỉ dựng chuyển động cho phần đang thấy.

1. So dữ liệu theo mục 2. Giữ lessonId và vị trí cuộn, không lưu RenderBox qua await.
2. Từ 0–200 ms hiện dấu tích, đồng thời cập nhật vòng trong 420 ms. Từ 200–550 ms tô đoạn nối. Từ 550–900 ms mở khóa. Từ 900–1150 ms nhấn node đích. Không cộng thêm chuỗi này vào màn kết quả.
3. Nếu hai node không cùng hiện diện hoặc đổi hướng màn hình, bỏ đường nối. Chỉ cuộn tới đích khi người học chọn tiếp tục và chưa kéo tay. Không tự cuộn khi quay lại xem bài cũ.
4. Dừng controller khi route mất hiệu lực. Kiểm tra delayed callback cả mounted lẫn phiên dữ liệu. Giới hạn pulse như hiện có. Test cuộn nhanh, đổi tab, đổi khóa, dữ liệu offline và bài cuối không có đích.

## 5. Vocabulary • B2, B3

**B2** bắt đầu tại core/widgets/quick_save_word_sheet.dart. Chụp nguồn trước khi đóng sheet, kiểm tra hostContext.mounted và route đang hiển thị sau mỗi await. Tách chọn phản hồi khỏi thao tác lưu. Chặn gửi hai lần. Không gọi lại lưu để chạy hiệu ứng.

| Kết quả theo thứ tự xét | Phản hồi duy nhất |
|---|---|
| Lỗi lưu | Giữ lỗi và khả năng thử lại, không phát thành công |
| Thêm deck thiếu một phần | Giữ thông báo phần thất bại, không ngụ ý mất từ đã lưu |
| Đủ deck đã chọn | Xác nhận đúng số bộ sưu tập |
| Đã có, được lên lịch ôn | Biểu tượng lịch và thông báo hiện có |
| Đã có, không thay đổi | Dấu tích tĩnh |
| Từ mới | Thẻ 600 ms bay đến thư viện nếu có đích thật, nếu không dùng xác nhận tại chỗ |

Kiểm thử từ Chat, News, Podcast, Learning. Không giả định mọi host có tab thư viện. Tránh overlay trên bàn phím, phụ đề và điều khiển phát. Không sửa từng host để nhân bản logic.

**B3** giữ gesture lật thẻ và thứ tự do provider quyết định. Chỉ chuyển thẻ sau khi xác nhận đánh giá. Lỗi giữ thẻ và cho retry. Bỏ lượt phản hồi cũ nếu chuyển deck. Chỉ phát thành thạo khi trạng thái đi vào VocabularyStatus.mastered, không suy từ một lần nhớ đúng. SessionCompleteScreen là nơi duy nhất kỷ niệm kết thúc. Phân biệt xong phiên với xong toàn deck. Test vuốt liên tục, phiên rỗng, ôn lại từ mastered và app chuyển nền.

## 6. Today Plan • B1

Ở today_plan_page.dart so hai TodayPlanSnapshot ổn định của cùng người và ngày theo quy ước ngày hiện tại của app. today_plan_models.dart không có taskId. Dùng type và destination chỉ khi duy nhất và ổn định. Nếu đổi mục tiêu, có khóa trùng hoặc đổi danh sách thì lấy baseline mới, không phát thưởng.

- Tổng bằng 0 là trạng thái trống. Khi nhiệm vụ chuyển sang hoàn tất, vẽ check, FxCount đổi số, LearningProgressMotion nhận snapshot.progress. Dùng cùng snapshot cho cả ba.
- Chỉ làm nổi bật nextTask khi completedCount < totalCount và task thực sự chưa xong. Getter có thể trả tasks.first khi đã xong hết.
- Khi cùng tập nhiệm vụ chuyển từ chưa đủ sang đủ với tổng dương, kỷ niệm một lần trong ngày. Tái sử dụng khóa theo tài khoản và ngày trong vòng đời phiên. Không phát lại khi mở app đã đủ, qua nửa đêm, pull-to-refresh hoặc xóa bớt nhiệm vụ. Nhường chỗ cho streak. Không tạo lịch thưởng mới.
- Test 2/5 → 3/5, 4/5 → 5/5, 0/0, 4/5 → 4/4 do đổi tập, tải từng phần, đổi tài khoản, qua ngày.

## 7. Mistake Notebook • B1

Giữ _mutate và _loadEntries(showSpinner: false) làm nguồn cập nhật. Theo dõi ID đang chờ để tránh nhấn lặp. Sau thành công và tải lại đúng phiên, so danh sách theo entry.id. Mọi nhánh lỗi phải nhả khóa thao tác. Nếu ghi thành công nhưng đọc lại lỗi, cho tải lại dữ liệu, tránh gửi lại mutation tự động.

| Bộ lọc | Đánh dấu đã ôn | Mở lại |
|---|---|---|
| Tất cả | Đổi trạng thái tại chỗ | Đổi ngược tại chỗ |
| Chưa ôn | Check rồi thu gọn hàng rời bộ lọc | Hàng xuất hiện nếu khớp |
| Đã ôn | Thêm hàng nếu khớp | Thu gọn hàng rời bộ lọc |

Dùng key ổn định, giữ vị trí cuộn và focus gần hàng vừa thay đổi. Không chạy hai animation xóa cho cùng hàng. Đếm theo tập gốc. Chỉ kỷ niệm khi thao tác đánh dấu giúp số chưa ôn thật sự từ dương về 0. Xóa, tìm kiếm, đổi lọc hay tải rỗng không được kích hoạt. Test hai thao tác trả kết quả ngược thứ tự, đổi lọc giữa chừng, lỗi mạng và xóa hàng cuối.

## 8. Danh mục 16 asset • A5 sản xuất, A/B tích hợp

[Danh sách tên và thời lượng](ANIMATION_CONTRACT.md) là nguồn quy ước duy nhất. Bảng dưới mô tả storyboard và điểm gắn. Tên được đặt trước, chưa phải file đã có.

| # | Asset | Hình và chuyển động | Nơi dùng |
|---|---|---|---|
| 1 | course-enrolled | Bìa mở, trang lật, hai sao | A2 đích đăng ký |
| 2 | lesson-complete | Sách khép, dấu tích bật | A4 kết quả |
| 3 | lesson-unlocked | Chốt bật, khóa mờ đi | A2 node |
| 4 | unit-complete | Huy chương hạ xuống, sao bung | A4 kết quả |
| 5 | course-complete | Cúp nổi lên, pháo giấy hai mép | A4 kết quả |
| 6 | perfect-score | Sao vàng nảy, tia ngắn | A4 kết quả |
| 7 | answer-correct | Nét check và vài chấm sáng | A3 đáp án |
| 8 | heart-lost | Tim co và tách mảnh | A3 thanh tim |
| 9 | combo-5 | Lửa nhỏ bùng một nhịp | A3 nếu đủ dữ liệu |
| 10 | combo-10 | Lửa cao và tia ngắn | A3 nếu đủ dữ liệu |
| 11 | word-saved | Thẻ trượt vào sách | B2 xác nhận lưu |
| 12 | word-mastered | Sao đóng lên thẻ | B3 kết quả ôn |
| 13 | deck-complete | Chồng thẻ khép lại | B3 kết thúc bộ |
| 14 | daily-goal-complete | Dấu tích đóng lên lịch | B1 hoàn thành ngày |
| 15 | mistakes-cleared | Sổ khép, dấu tích | B1 hết lỗi chưa ôn |
| 16 | level-up-learning | Huy hiệu nâng lên một bậc | Dự phòng, chờ tín hiệu tăng cấp và duyệt phạm vi |

Ưu tiên 11–15 để B tích hợp, sau đó 2–8, cuối cùng 1, 9, 10, 16. Chỉ đóng gói asset có nơi gọi đã kiểm tra. Với từng file, kiểm tra JSON, thời lượng (op − ip)/fr, render khung đầu, đỉnh, cuối, vùng trong suốt và cạnh cắt. So dung lượng build trước và sau. Không nhúng bitmap, font hay văn bản vào JSON. Kiểm tra thật bằng Flutter trước khi thay fallback.

## 9. Kiến trúc và phòng nợ kỹ thuật

| Nhu cầu | Dùng lại | Tránh |
|---|---|---|
| Thanh và số | LearningProgressMotion, FxProgress, FxCount | Ba controller cho cùng một giá trị |
| Phản hồi nhỏ | FxPop, FxNudge, FxPulse, FxBurst | Rebuild toàn trang mỗi frame |
| Di chuyển giữa hai vị trí | FxFlight và budget sẵn có | Tọa độ cố định hoặc đích ngoài màn hình |
| Kết quả | FxCelebrationStage và FxMilestoneScope | Overlay độc lập chạy cạnh streak |
| Máy yếu | FxPolicy, FxFrameMonitor | Lặp vô hạn và tải toàn bộ catalog lúc mở app |

Dữ liệu đi từ provider → so trạng thái đã xác nhận → chọn tối đa một phản hồi → hiển thị → giải phóng. Không ghi nghiệp vụ trong build, animation listener hay onComplete. Không tạo global event bus. Chỉ trích helper thuần khi có nhiều nhánh cần test. Dùng ID theo phiên, không dùng thời gian hiện tại làm key. Tắt hoạt ảnh phải giữ thông tin cuối, không trì hoãn nút bấm. Kiểm tra cả trường hợp bật giảm chuyển động giữa chừng.

B4 đo Home và Profile trước khi sửa. Ghi lại màn hình, thao tác, số lần rebuild hoặc replay, thiết bị và bằng chứng trước/sau. Nếu không tái hiện được thì đóng bằng kết quả khảo sát. Không thay theme hay viết lại layout trong PR chuyển động.

## 10. Lộ trình, bàn giao và điều kiện gộp

| Đợt | Track A | Track B | Điểm đối chiếu |
|---|---|---|---|
| 0 | A1 đã có code | Đọc hợp đồng, kiểm tra baseline | Chạy test A1, xác minh cập nhật khi quay về |
| 1 | A2 detail và roadmap | B1 Today Plan và sổ lỗi | So thứ tự cập nhật, danh sách trống và refresh |
| 2 | A3 phản hồi câu, A5 nhóm B | B2 lưu từ | Cùng kiểm tra host Learning, không chạm file của nhau |
| 3 | A4 kết quả, A5 nhóm A | B3 ôn tập | Xác minh một celebration tại một thời điểm |
| 4 | Kiểm tra tích hợp và gỡ asset chết | B4 khảo sát và sửa có bằng chứng | Rà scope, hiệu năng và accessibility |

Mỗi lát cắt có commit độc lập, test và cách hoàn tác. Cả hai nhánh con lấy bản mới nhất của nhánh chung trước khi review. Nếu phải đổi hợp đồng thì cập nhật hợp đồng trước, giữ fallback cũ tới khi hai bên đồng bộ. PR con ghi mã việc, file, ảnh hoặc video, lệnh đã chạy, lỗi tồn đọng và phần chưa kiểm chứng. Review chéo theo [REVIEW.md](REVIEW.md). Chỉ gộp sau phê duyệt. Khi hồi quy, revert riêng commit giao diện liên quan, giữ dữ liệu và provider.
