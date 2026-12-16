# LexiLingo Technical Debt Register — 2026-12-14

Audited by: Kaiser và agent điều phối, với kiểm tra riêng backend, AI, Flutter và admin.

Phạm vi gồm các thay đổi chưa commit trên workspace sau đợt sửa trong `learning-api-audit-2026-12-14.md`. Báo cáo giữ lại kết quả quét ban đầu để đối chiếu với bản sửa. Không truy cập production.

## Sau khi sửa trên workspace

Đã sửa 14 mục trong mã nguồn và bổ sung kiểm thử hồi quy. Chưa triển khai production. Phần từ “Kết quả quét ban đầu” trở đi ghi lại hiện trạng và số dòng **trước khi sửa**.

| Mục | Cách phòng tái diễn | Kiểm thử tiêu biểu |
|---|---|---|
| BE-01 | Khóa người dùng trước khi tìm lượt mở. Unique index chỉ áp dụng cho lượt chưa kết thúc. | `test_active_attempt_migration.py`, `test_learning_api_audit_regressions.py` |
| BE-02 | Kiểm tra khóa học đã xuất bản cho nội dung, ngữ cảnh, audio, roadmap, bắt đầu và thao tác trên lượt học. Đối tác cũng phải tuân thủ điều kiện xuất bản. | `test_integration_courses_api.py`, `test_learning_api_audit_regressions.py` |
| BE-03 | Đọc danh sách host CSV hoặc JSON. Ngày hết hạn trống được bỏ qua, ngày có giá trị phải có múi giờ. | `test_config_security.py` đọc trực tiếp `.env.example` |
| FL-01, FL-02 | Chạy một batch mỗi lúc. Kiểm tra phiên và chủ sở hữu token trước khi gửi hoặc thử lại. Giữ việc chưa gửi khi đổi tài khoản. | `sync_queue_lifecycle_runner_test.dart`, `account_data_isolation_test.dart` |
| FL-03 | Chỉ truy vấn News hiện hành được cập nhật dữ liệu, lỗi và trạng thái tải. | `news_provider_requests_test.dart` |
| AD-01, AD-02 | Giữ thứ tự 0 và tách dữ liệu theo bộ lọc bằng React Query. | `CoursesPage.test.tsx`, `LessonsPage.test.tsx`, `UnitsPage.test.tsx` |
| AD-03, AD-04 | Chờ lần poll trước kết thúc, hủy khi đổi job hoặc thực hiện thao tác. Chỉ GET và HEAD tự chuyển sang host dự phòng. | `JobPolling.test.tsx`, `api.fallback.test.ts` |
| AI-01 | Redis cấp quyền xử lý nguyên tử. Chỉ chủ khóa còn hiệu lực được gia hạn, ghi kết quả và giải phóng khóa. | `test_lexi_redis_claims.py` chạy 16 yêu cầu đồng thời trong CI |
| AI-02 | Tách chỉ mục theo bộ mã hóa và số chiều, chỉ thay cache sau khi dựng thành công. | `test_topic_routing.py`, `test_ai_debt_regressions.py` |
| AI-03, AI-04 | Đưa toàn bộ lượt Llama sang một worker riêng. Bộ nhớ dự phòng giới hạn 512 phiên và xóa sau 24 giờ không hoạt động. | `test_ai_debt_regressions.py` kiểm tra hủy tác vụ, TTL và loại bỏ phiên ít dùng nhất |

### Lưu ý khi triển khai

- Chạy `alembic upgrade head` trong `backend-service`. Revision `d72e819bc3a4` chặn ghi vào `lesson_attempts` trong lúc xử lý dữ liệu và tạo index. Nên chọn giờ ít tải nếu bảng lớn.
- Với mỗi cặp người học và bài học, migration ưu tiên lượt mới nhất còn mạng, sau đó đến lượt mới nhất nếu tất cả đã hết mạng. Lượt trùng bị đánh dấu không đạt với thời điểm kết thúc bằng thời điểm bắt đầu để tránh cộng hoạt động cũ vào ngày triển khai. Giữ nguyên lịch sử trả lời. Downgrade chỉ bỏ index và không mở lại các lượt trùng.
- Khi gỡ xuất bản, API trả 404 và giữ tiến độ để tiếp tục sau khi xuất bản lại. API quản trị vẫn dùng quyền riêng.
- Các worker AI cần dùng chung Redis. Bộ nhớ cục bộ không đồng bộ giữa các tiến trình. Khi thay phiên bản, tránh để worker cũ và mới cùng xử lý một khóa trong lúc còn yêu cầu đang chạy.
- Khi Redis mất kết nối, yêu cầu chat có khóa chống trùng trên production có thể trả 503. Redis và MongoDB ghi riêng. Nếu MongoDB đã lưu nhưng Redis chưa ghi được phản hồi hoặc lượt ghi kéo dài quá thời hạn khóa 120 giây, việc thử lại vẫn có thể tạo bản ghi trùng.

### Kiểm chứng sau sửa

Các đợt chạy bên dưới có phần trùng nhau. Không cộng dồn số ca.

| Khu vực | Kết quả cục bộ |
|---|---|
| Backend | 351 ca đạt với PostgreSQL. Chạy lại 2 ca về migration và start đồng thời sau khi bổ sung dữ liệu trùng thời điểm, cả hai đạt. Alembic nâng từ DB trống, hạ một revision và nâng lại thành công. |
| AI | 361 ca đạt, 1 bỏ qua trong bộ mở rộng. Bộ kiểm tra xử lý khóa đạt 97 ca. Chạy lại bộ CI với Redis thật đạt 19 ca. Các bài kiểm tra mô hình dùng dữ liệu giả lập và chế độ offline. |
| Flutter | 515 ca đạt, 2 ca chỉ hỗ trợ web được bỏ qua. Chạy lại nhóm liên quan đạt 214 ca. Analyzer sạch trên 13 tệp thay đổi. |
| Admin | Toàn bộ 431 ca Vitest đạt sau khi đợi ảnh cũ tải trước khi kiểm tra retry. TypeScript không báo lỗi. |
| CI | `actionlint .github/workflows/ci.yml` và `git diff --check` đạt. Chưa chạy GitHub Actions từ xa hoặc E2E thiết bị thật. |

## Kết quả quét ban đầu

- **14 phát hiện:** CRITICAL 0 | HIGH 5 | MEDIUM 9 | LOW 0 | INFO 0. Tất cả đều **OPEN** tại thời điểm quét.
- Ưu tiên nhất: đồng bộ offline sai tài khoản; quyền truy cập bài chưa xuất bản; race khi bắt đầu bài học.
- Backend có 3 mục HIGH, đều có tình huống tái hiện cụ thể. Ranh giới phiên đăng nhập của Flutter là mục có nguy cơ ghi dữ liệu sai người dùng rõ nhất.
- Các mục admin chủ yếu là xử lý phản hồi bất đồng bộ và payload sai ý nghĩa; không phải lỗi TypeScript.
- Hai mục có điều kiện cấu hình rõ ràng: local Llama chỉ khi bật cờ; mutation fallback chỉ khi có host dự phòng. Không khẳng định chúng đang xảy ra production.
- Không dùng số dòng, số TODO, lint style hoặc số test graph báo thiếu để kết luận một đoạn mã là technical debt.

| ID | Mức | Nhóm chính | Vấn đề |
|---|---|---|---|
| FL-01 | HIGH | DATA | Batch offline của A gửi bằng phiên B |
| BE-02 | HIGH | SEC | Khóa chưa xuất bản vẫn cho đọc/bắt đầu bài |
| BE-01 | HIGH | DATA | Hai request start tạo hai lượt học đang mở |
| BE-03 | HIGH | CFG | Giá trị trong env mẫu làm backend không khởi động |
| AI-01 | HIGH | REL | Idempotency đọc rồi claim có khoảng đua |
| AI-02 | MEDIUM | REL | Fallback embedding phá tính nhất quán cache/index |
| AI-03 | MEDIUM | ASYNC | Local Llama chạy sinh token trên event loop |
| AI-04 | MEDIUM | SCALE | RAM session store không TTL/giới hạn tổng session |
| FL-02 | MEDIUM | REL | Cờ chống chạy queue trùng đặt sau await |
| FL-03 | MEDIUM | REL | Phản hồi News cũ ghi đè bộ lọc mới |
| AD-01 | MEDIUM | DATA | Thứ tự 0 bị đổi thành độ dài danh sách |
| AD-02 | MEDIUM | REL | Bảng quản lý nhận dữ liệu của bộ lọc cũ |
| AD-03 | MEDIUM | REL | Poll chồng lấn phục hồi trạng thái job cũ |
| AD-04 | MEDIUM | REL | Fallback tự phát lại POST không có idempotency |

## Findings

### FL-01 — [HIGH][DATA] Hàng đợi tài khoản A có thể ghi vào tài khoản B

**File:** `flutter-app/lib/core/services/sync_queue_lifecycle_runner.dart:62`, `:70`, `:75`; `flutter-app/lib/core/network/api_client.dart:63`; `flutter-app/lib/core/services/background_sync_queue_service.dart:165`.

**Pattern:** runner đọc scope một lần cho batch, nhưng từng POST lấy auth header ở thời điểm gửi. Không có kiểm tra scope/session epoch trước mỗi dispatch; job thành công bị xóa khỏi queue theo ID.

**Trigger/impact:** chọn batch của A → đổi đăng nhập sang B trong lúc chờ → job từ vựng của A được gửi bằng Bearer B và sau đó bị xóa khỏi queue A. Đây là ghi nhầm dữ liệu giữa tài khoản, không chỉ hiển thị cache cũ. Runner ở app root (`main.dart:305`, `:318`) không dừng theo reset đăng xuất (`features/auth/presentation/user_session_sync.dart:193`).

**Evidence:** probe thực thi runner và ApiClient, giả HTTP bên ngoài: queue scope A, payload `private-A-word`, header `Bearer B`. Tái hiện kể cả khi ProgressRefreshCoordinator đã chuyển phiên từ A sang B. Queue bền hiện chỉ áp dụng khi `!kIsWeb`.

**Fix:** capture session epoch và scope; kiểm tra lại trước từng lần dispatch, không gửi/xóa job chưa thực thi khi phiên thay đổi. Gắn vòng đời runner với đăng nhập/đăng xuất. Kiểm tra scope trong cùng đường tạo header/gửi request để không tạo một khoảng đua mới giữa hai thao tác.

**Blast radius:** đồng bộ từ vựng offline mobile; job Lexi có thể bị gửi sai phiên và retry lỗi, dù server còn kiểm tra ownership phiên chat.

### BE-02 — [HIGH][SEC] Publication gate không được áp dụng ở endpoint bài học

**File:** `backend-service/app/routes/learning.py:157`, `:268`; đối chiếu `backend-service/app/routes/courses.py:235`.

**Pattern:** course detail từ chối khóa chưa xuất bản; start/content chỉ tìm Lesson theo ID và kiểm tra thứ tự học. Không kiểm tra `Course.is_published` tương ứng.

**Trigger/impact:** người học giữ ID bài của một khóa vừa bị gỡ xuất bản vẫn đọc và bắt đầu bài. Publication/review gate của admin không bảo vệ các đường gọi trực tiếp này. Người có ID cũng có thể tiếp cận nội dung bản nháp; không cần khẳng định UUID có thể đoán được để tái hiện lỗi.

**Evidence:** HTTP qua ứng dụng thật với PostgreSQL: course detail **404**, lesson content **200**, lesson start **200** sau khi đặt khóa `is_published=False`.

**Fix:** một helper truy cập lesson dành cho learner kiểm tra lesson, course publication và sequence; dùng chung cho content/start/context/audio và xét lại attempt đang mở khi gỡ xuất bản. Giữ đường admin/partner có quyền riêng thay vì đưa ngoại lệ ngầm vào helper learner. Thêm regression cho published → unpublished khi người dùng đã biết ID.

**Blast radius:** tất cả endpoint learner nhận trực tiếp lesson ID; publication/review workflow.

### BE-01 — [HIGH][DATA] Start lesson không giữ invariant một lượt đang mở

**File:** `backend-service/app/routes/learning.py:163`, `:172`, `:224`; `backend-service/app/models/progress.py:157`.

**Pattern:** SELECT lượt chưa kết thúc rồi INSERT riêng, không khóa user và không có uniqueness cho lượt đang mở. Lần resume sử dụng `scalar_one_or_none()`.

**Trigger/impact:** hai tab hoặc retry start đồng thời cùng đọc không có lượt → tạo hai ID. Request start tiếp theo gặp `MultipleResultsFound`, chặn khả năng mở/resume bài. Khóa ở answer/complete đã sửa trước đây không bảo vệ đường start này.

**Evidence:** hai request trên hai kết nối PostgreSQL thật được đồng bộ sau bước kiểm tra lượt cũ: cả hai trả 200 với hai ID khác nhau; DB có 2 active attempts; lần gọi sau ném `MultipleResultsFound` (thành lỗi server ở HTTP thực).

**Fix:** serialize start theo cùng user lock order đang dùng ở answer/complete, rồi đọc lại trạng thái dưới khóa. Xử lý các active duplicate đã tồn tại theo chính sách rõ ràng, không âm thầm bỏ dữ liệu. Bổ sung test hai start cùng lúc và resume sau đó.

**Blast radius:** mở/resume mọi bài học; nhiều tab và retry sau mất phản hồi.

### BE-03 — [HIGH][CFG] Env mẫu không đi qua được bộ chuẩn hóa Settings

**File:** `backend-service/.env.example:44`, `:76`; `backend-service/app/core/config.py:72`, `:158`, `:164`.

**Pattern:** env mẫu dùng comma-separated `ALLOWED_HOSTS`; trường `list[str]` bị settings source giải mã JSON trước khi `field_validator(mode='before')` được gọi. Trường datetime optional có env mẫu rỗng nhưng validator chạy sau bước parse datetime và không xử lý chuỗi rỗng.

**Trigger/impact:** cấu hình theo mẫu có thể làm ứng dụng hoặc pytest dừng ngay khi import Settings, trước khi mở API. Đây cũng là lý do kiểm thử trước phải tách cấu hình khỏi `.env` local.

**Evidence:** probe riêng chỉ dùng giá trị giả, không đọc `.env`: `ALLOWED_HOSTS=localhost,127.0.0.1` → `SettingsError` ở EnvSettingsSource; đổi hosts sang JSON hợp lệ nhưng đặt `LEARNER_STATE_INTERNAL_TOKEN_PREVIOUS_EXPIRES_AT=''` → `ValidationError datetime_from_date_parsing`.

**Fix:** chọn một hợp đồng hosts thống nhất: JSON ở tài liệu/env mẫu hoặc source giải mã có kiểm soát hỗ trợ cả JSON và CSV. Chuẩn hóa blank datetime thành None trước parse. Thêm test khởi tạo Settings từ các giá trị env mẫu trong tiến trình sạch, không monkeypatch ứng dụng để né lỗi.

**Blast radius:** bootstrap backend, local onboarding, CI/deploy khi dùng các định dạng cấu hình đã được tài liệu hóa.

### AI-01 — [HIGH][REL] Đọc cache và claim không nguyên tử

**File:** `ai-service/api/services/lexi_chat_service.py:425`; `ai-service/api/services/lexi_idempotency_store.py:97`, `:109`.

**Pattern:** `get(result)` rồi `claim(inflight)` là hai bước riêng. Inflight lock dùng giá trị cố định `"1"`; release xóa không kiểm tra owner.

**Trigger/impact:** A đọc miss → B lưu kết quả hoàn tất và release → A claim thành công, được phép generate lại dù kết quả đã có. `/chat` và `/stream` cùng dùng helper; có thể phát sinh thêm chi phí và lượt lưu hội thoại. Nếu một claim hết TTL rồi được request khác nhận, release của owner cũ còn có thể xóa claim mới.

**Evidence:** probe chạy helper thật, chèn completion giữa hai thao tác: A nhận None/quyền generate trong khi store vẫn có `{'answer': 'already completed'}`. Graph xác nhận cả `lexi_chat` và `lexi_stream_chat` gọi helper.

**Fix:** atomic read-or-claim; tối thiểu kiểm tra lại result/hash sau claim trước khi generate. Gắn owner token và dùng compare-and-delete/CAS khi release. Giữ cùng semantics cho Redis và memory fallback; test các interleaving hoàn tất/TTL/retry.

**Blast radius:** idempotency của cả chat thường và chat stream, đặc biệt fallback sau client timeout.

### AI-02 — [MEDIUM][REL] Fallback embedding không giữ cùng không gian vector

**File:** `ai-service/api/services/embedding_service_v3.py:116`, `:145`, `:150`; `ai-service/api/services/retrieval_service_v3.py:483`, `:491`, `:529`.

**Pattern:** một lần encode có thể dùng cloud, lần khác fallback local/hash 384 chiều, trong khi topic matrix vẫn giữ vector từ provider trước. Cache chỉ so metadata concepts, không version theo encoder. Metadata còn được gán trước khi dựng embedding thành công.

**Trigger/impact:** cloud hoạt động lúc tạo index nhưng lỗi lúc embed query → matmul sai chiều; kể cả cùng số chiều, vector khác encoder cũng không thể so trực tiếp. Một lần encode lỗi sau khi metadata được gán có thể khiến lần retry bỏ qua rebuild và giữ cache rỗng/cũ.

**Evidence:** actual `route_to_topics` với provider giả 4 chiều → fallback 384 chiều ném ValueError. Probe encode lỗi một lần cho thấy retry không gọi encoder lần hai. **Không kết luận toàn API trả 500:** `trace_cag/retrieve.py:264` bắt lỗi và chuyển MiniLM gateway; hậu quả đã xác minh là mất đường dense/topic retrieval dự kiến.

**Fix:** cache/index mang model/provider/dimension/version; query và corpus phải dùng cùng encoder. Rebuild/switch index nhất quán khi đổi provider. Chỉ publish metadata và matrix mới sau khi dựng thành công.

**Blast radius:** TRACE-CAG dense retrieval và topic routing khi provider thay đổi hoặc lỗi tạm thời.

### AI-03 — [MEDIUM][ASYNC] Local Llama inference chặn event loop khi bật

**File:** `ai-service/api/services/llama_kv_service.py:68`, `:79`, `:83`, `:193`; điều kiện chọn tại `ai-service/api/services/trace_cag/generate.py:812`.

**Pattern:** tokenize, KV eval, sinh token và evict chạy đồng bộ bên trong async handler; async lock chỉ serialize, không chuyển CPU work khỏi event loop. Chỉ model loading được offload.

**Trigger/impact:** khi `TRACECAG_ENABLE_LOCAL_LLAMA_KV=true`, inference giữ event loop của worker, trì hoãn các request/SSE/heartbeat khác. Cờ mặc định false nên không khẳng định đường này đang hoạt động production.

**Evidence:** probe chạy đường generate với tác vụ đồng bộ giả 200 ms: timer không liên quan dự kiến 10 ms thực thi sau 216 ms. Đây là kiểm tra scheduling, không phải benchmark model thật.

**Fix:** chuyển toàn bộ thao tác model/KV của một lượt sang worker chuyên dụng và serialize ở đó; quản lý hủy request mà không giải phóng model cho lượt khác khi worker còn chạy. Test responsiveness và cancellation.

**Blast radius:** mọi request chia sẻ event loop với local Llama trên cùng worker, khi tùy chọn này được bật.

### AI-04 — [MEDIUM][SCALE] Session RAM store không có TTL hoặc giới hạn tổng

**File:** `ai-service/api/services/lexi_session_store.py:27`, `:47`, `:111`, `:116`; `ai-service/api/services/lexi_chat_service.py:633`.

**Pattern:** memory dictionaries không eviction/expiry; giới hạn message chỉ áp dụng trong từng session. `init_messages()` luôn thêm bucket RAM, kể cả Redis khỏe, trái với mô tả no-op for Redis.

**Trigger/impact:** tạo nhiều session làm số bucket tăng suốt vòng đời worker. Khi fallback memory, cả metadata và message của session cũ vẫn ở RAM; Redis TTL không dọn các dictionary này.

**Evidence:** probe giữ lại 1.002 session, gồm metadata có timestamp năm 2000. Đường tạo session thực gọi `init_messages`; không chỉ là một helper không được dùng.

**Fix:** Redis path không tạo bucket memory; fallback có TTL và giới hạn số session/tổng bộ nhớ. Cleanup đồng thời metadata và message, test expiry và boundary cap.

**Blast radius:** RAM của từng AI worker và độ tin cậy của degraded mode khi Redis lỗi.

### FL-02 — [MEDIUM][REL] Hai trigger queue có thể chạy cùng một batch

**File:** `flutter-app/lib/core/services/sync_queue_lifecycle_runner.dart:60`, `:62`, `:67`; `flutter-app/lib/core/services/background_sync_queue_service.dart:161`.

**Pattern:** kiểm tra `_isProcessing` trước await nhưng chỉ đặt true sau await lấy user scope. Queue đọc pending rồi xử lý, không claim item nguyên tử.

**Trigger/impact:** resume và connectivity-restored cùng lúc đều vượt cờ, đọc cùng job và dispatch hai lần. Tác hại phụ thuộc idempotency từng endpoint; không thể coi một header idempotency là bảo đảm server đã triển khai nó.

**Evidence:** probe điều khiển hai lần await scope cho cùng thời điểm, quan sát `processPending` của queue được gọi 2 lần.

**Fix:** đặt cờ trước await đầu tiên, đưa toàn bộ scope lookup và xử lý vào try/finally. Test hai trigger đồng thời và nhánh scope rỗng/lỗi vẫn nhả cờ. Kết hợp với FL-01 nhưng giữ riêng invariant session và invariant một runner.

**Blast radius:** mọi loại job offline khi app resume và có sự kiện mạng đồng thời.

### FL-03 — [MEDIUM][REL] News không phân biệt các truy vấn trong cùng phiên

**File:** `flutter-app/lib/features/news/presentation/providers/news_provider.dart:72`, `:84`, `:86`, `:115`, `:132`.

**Pattern:** `resetEpoch` chống phản hồi từ tài khoản cũ, nhưng không đổi theo category/level/search. Request cũ vẫn được cập nhật danh sách, error và loading của truy vấn mới.

**Trigger/impact:** chọn science rồi business; response business về trước, science về sau → UI chọn business nhưng hiển thị bài science. Cùng rủi ro với CEFR/search và trang phân trang.

**Evidence:** probe provider thật với HTTP/repository external dependency điều khiển thời điểm trả: `selectedCategory=business`, articles thuộc science. Test hiện có bảo vệ quiz/article quiz cũ, chưa kiểm tra các request danh sách.

**Fix:** generation cho toàn bộ truy vấn article/filter/search; capture query/page trước await; chỉ generation hiện tại được cập nhật data/error/loading. Định nghĩa riêng quy tắc append của pagination để không ghép hai bộ lọc.

**Blast radius:** danh sách News, tìm kiếm và bộ lọc CEFR/category.

### AD-01 — [MEDIUM][DATA] Thứ tự 0 bị thay bằng độ dài danh sách

**File:** `admin-service/src/pages/LessonsPage.tsx:217`; `admin-service/src/pages/UnitsPage.tsx:127`.

**Pattern:** `form.order_index || lessons.length/units.length` coi 0 là thiếu, trong khi UI và schema backend cho phép vị trí 0.

**Trigger/impact:** đã có 3 bài, nhập thứ tự 0 để tạo bài đầu → payload gửi 3, thay đổi vị trí trong roadmap và điều kiện mở khóa. Đây là sai dữ liệu do payload, không phải lỗi hiển thị.

**Evidence:** đối chiếu hai biểu thức thực, input `min={0}` và schema `order_index ge=0`; ví dụ `0 || 3 === 3`.

**Fix:** gửi nguyên giá trị số đã validate; đặt mặc định lúc reset form thay vì dùng truthy fallback. Test tạo vị trí 0 khi danh sách không rỗng.

**Blast radius:** tạo unit và lesson trên admin, thứ tự học phía Flutter.

### AD-02 — [MEDIUM][REL] Phản hồi bảng quản lý cũ ghi đè filter mới

**File:** `admin-service/src/pages/CoursesPage.tsx:115`, `:131`, `:141`; `admin-service/src/pages/LessonsPage.tsx:124`, `:131`, `:169`.

**Pattern:** mỗi thay đổi filter/page gọi request mới; mọi phản hồi đều cập nhật state mà không generation guard, abort hoặc query key. `setLoading(false)` cũng không thuộc riêng request hiện tại.

**Trigger/impact:** A1 chậm, chuyển B2, response B2 về trước, response A1 về sau → dropdown B2 nhưng bảng A1. Lessons còn có thể mang units của khóa cũ, làm lựa chọn chỉnh sửa dựa trên dữ liệu không đúng ngữ cảnh.

**Evidence:** đối chiếu toàn bộ đường load/effect; không có guard tương ứng. Các test hiện có xác minh tham số tải, chưa đảo thứ tự trả response. Mục này xác minh bằng source trace, không khẳng định đã chạy browser repro.

**Fix:** dùng query key đầy đủ với cơ chế query sẵn có của admin hoặc generation guard cho data/error/loading. Áp dụng cả loadUnits theo course, không chỉ bảng lessons. Test deferred responses trả ngược thứ tự.

**Blast radius:** quản lý khóa học, bài học và units/filter liên quan.

### AD-03 — [MEDIUM][REL] Poll job có thể phục hồi trạng thái cũ sau mutation

**File:** `admin-service/src/components/ranking-agent/RankingAgentDrawer.tsx:57`; `admin-service/src/components/notification-campaign/NotificationCampaignDrawer.tsx:58`.

**Pattern:** `setInterval(async ..., 2500)` không đợi request trước; cleanup chỉ xóa timer, không vô hiệu hóa response đang chạy. `updateJob` áp dụng mọi kết quả.

**Trigger/impact:** poll cũ nhận generating/calculating → cancel/apply đã hoàn tất → poll cũ trả sau, ghi trạng thái active trở lại. UI và danh sách có thể báo sai trạng thái và bật polling lại; việc hủy timer không ngăn response cũ.

**Evidence:** source trace interval/update/cleanup và mutation paths. Chưa có browser repro cho interleaving này, chưa thấy test riêng của hai drawer; không gán lỗi tương tự cho ContentAgentDrawer vốn có bộ test riêng.

**Fix:** một poll tại một thời điểm bằng recursive timeout sau await; generation/AbortSignal; vô hiệu hóa response cũ khi job hoặc mutation thay đổi. Test poll chậm trả sau cancel/apply/terminal response.

**Blast radius:** theo dõi và thao tác ranking jobs, notification campaign jobs trong admin.

### AD-04 — [MEDIUM][REL] Host fallback tự replay mutation

**File:** `admin-service/src/lib/api.ts:92`, `:109`; `admin-service/src/lib/adminApi.ts:538`; `backend-service/app/routes/admin_courses.py:442`.

**Pattern:** fetch primary ném TypeError thì gửi lại cùng options tới fallback, không phân biệt method. Tạo khóa học bằng POST không có idempotency key được backend bảo đảm.

**Trigger/impact:** primary đã commit nhưng response bị mất; client POST lại fallback → tạo trùng tài nguyên/job. **Điều kiện:** phải cấu hình fallback host; mặc định đang để trống nên không khẳng định lỗi hiện hoạt trên production.

**Evidence:** probe chạy `api.ts` thực sau transpile với fetch giả lập commit rồi mất response: `committedMutations=2`. Test fallback hiện tại kiểm tra chọn host, không kiểm tra trường hợp mất response sau commit.

**Fix:** tự fallback các request đọc; mutation chỉ retry khi có idempotency end-to-end. Phân biệt failure trước khi gửi và kết quả không xác định sau gửi, hiển thị trạng thái có thể tra cứu thay vì ngầm tạo lần nữa.

**Blast radius:** mọi mutation qua API helper khi bật host fallback.

## Verification and limits

| Khu vực | Thực chạy ở lượt audit | Ý nghĩa |
|---|---|---|
| Backend | 2 probe HTTP + PostgreSQL thật | Tái hiện unpublished access và duplicate start; assertion xác nhận hành vi đang lỗi |
| Backend config | 2 subprocess với env giả | Tái hiện SettingsError/ValidationError; không đọc hay in secret thật |
| Flutter | 3 probe + 4 test hiện có | Xác nhận cross-account dispatch, runner reentry, News race; các test thường hiện có vẫn đạt |
| Flutter analyzer | 0 errors, 1 warning, 10 infos | Không coi lint style/unused import là phát hiện ưu tiên |
| AI | Probe offline trên helper/service thật; 4 cloud embedding unit tests đạt | Không gọi provider/model thật; timing Llama là scheduling probe với CPU work giả |
| Admin | TypeScript noEmit đạt; 35 tests trong 5 file đạt; mutation replay probe | Test hiện tại đạt không chứng minh các race chưa được test là an toàn |

Artifacts tạm:

- `/private/tmp/lexilingo-debt-probes/test_backend_debt.py`
- `/private/tmp/lexilingo-debt-backend-probes.log`
- `/private/tmp/lexilingo_flutter_debt_probe_test.dart`
- `/private/tmp/lexilingo-flutter-debt-probe.log`
- `/private/tmp/lexilingo-debt-flutter-analyze.log`
- `/private/tmp/lexilingo_ai_debt_probe.py`
- `/private/tmp/lexilingo_ai_embedding_probe.py`
- `/private/tmp/lexilingo_ai_llama_block_probe.py`
- `/private/tmp/lexilingo-ai-debt-tests.log`
- `/private/tmp/lexilingo-debt-admin-tests.log`
- `/private/tmp/lexilingo-debt-admin-tsc.log`

PostgreSQL kiểm thử riêng cổng 55439 đã được dừng sau probe. Không dùng DB production. Các probe tạm xác nhận lỗi để lập register; chưa chuyển chúng thành regression test cam kết sửa và chưa sửa nghiệp vụ trong lượt này.

Graph đã được hỏi trước khi đọc mã: 1.445 files, 15.208 nodes tại thời điểm index. Architecture overview trả 0 communities; hub/bridge/knowledge-gap tool lỗi xử lý repo_root. Vì vậy không dùng kết quả đó để kết luận hệ thống không có coupling, không suy ra tỷ lệ coverage. Các điểm quan trọng được kiểm tra lại bằng source, callers/tests query và probe.

Không thấy domain Flutter import ngược data/presentation trong lượt tìm này. Hai DatabaseHelper được kiểm tra có vai trò DB khác nhau, không đánh dấu trùng chỉ do tên. Việc graph tìm thấy hàm dài chỉ dùng để chọn chỗ đọc, không phải finding độc lập. Không chạy lại toàn bộ backend/Flutter suites và không chứng nhận E2E production.

## Debt Heat Map

Mỗi finding chỉ đếm vào nhóm chính trong bảng đầu để tránh cộng trùng.

| Service | ARCH | ASYNC | REL | SEC | SCALE | TEST | DEAD | COUP | CPLX | CFG | DATA |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| backend-service | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 1 | 1 |
| ai-service | 0 | 1 | 2 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| flutter-app | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| admin-service | 0 | 0 | 3 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |

## Top 5 First Strikes

Ưu tiên theo mức ảnh hưởng dữ liệu/quyền truy cập, phạm vi người dùng và chi phí sửa tương đối; không phải ước lượng giờ hay cam kết lịch.

1. **FL-01 + FL-02:** sửa vòng đời và tính độc quyền của queue trong cùng đợt; kiểm tra đổi A → B giữa batch, giữ nguyên queue A khi chưa gửi. Không tạo runner thứ hai hay dựa vào header idempotency chưa được server bảo đảm.
2. **BE-02:** tập trung publication/access gate cho đường learner, regression từ khóa đã xuất bản sang gỡ xuất bản; phân biệt quyền partner/admin rõ ràng.
3. **BE-01:** khóa start theo cùng thứ tự đã dùng ở answer/complete; kiểm tra và xử lý active duplicate hiện hữu theo chính sách trước mọi thay đổi constraint.
4. **BE-03:** thống nhất hợp đồng env, xử lý blank optional đúng tầng; kiểm thử khởi động từ env mẫu sạch để bỏ nhu cầu runner né dotenv.
5. **AI-01:** sửa read-or-claim và ownership trong cùng abstraction; test interleaving stream/chat hoàn tất, retry và lock expiry trước khi mở rộng tải.
