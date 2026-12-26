# Đồng bộ từ vựng LexiLingo

Chạy từ thư mục gốc của repo để kiểm kê dữ liệu và xem trước kết quả nhập.

```sh
cd backend-service
python scripts/vocabulary_sources.py
python -m scripts.sync_vocabulary
```

Cần cài phụ thuộc backend, đặt DATABASE_URL và SECRET_KEY và chạy migration hiện có trên PostgreSQL. Lệnh kiểm kê đầu tiên chỉ dùng thư viện chuẩn. Lệnh thứ hai mặc định xem trước, không ghi DB hay gọi dịch vụ ngoài. Chạy từ checkout đầy đủ vì image backend không có thư mục ai-service/data. Trên prod, chạy một container tạm từ image backend đang chạy, mount checkout ở chế độ chỉ đọc vào /repo và đặt thư mục làm việc là /repo/backend-service.

## Tiêu chuẩn nhập

Mọi đường nhập hàng loạt (sync_vocabulary và POST /admin/vocabulary/bulk-import) dùng chung `app/services/vocabulary_import_gate.py`. Một thẻ chỉ được ghi khi đủ: từ viết thường, từ loại, cấp độ CEFR, IPA, định nghĩa tiếng Anh thật, một câu ví dụ, và cho mỗi ngôn ngữ vi, es, fr, ja, ko, zh cả nghĩa ngắn lẫn định nghĩa dịch. Không có giá trị mặc định: thiếu từ loại thì không còn tự thành noun, thiếu cấp độ không thành A1. Thẻ thiếu không được ghi một phần mà được trả lại kèm danh sách phần thiếu. sync_vocabulary in cảnh báo ra stderr và ghi đầy đủ vào tệp `--report`, bulk-import trả về trong `errors`. Với `--translate`, Groq dịch trước rồi mới kiểm tra, không ghi rồi mới dịch.

Cơ sở dữ liệu giữ hai ràng buộc. `uq_vocab_lower_word_pos` không cho hai thẻ cùng từ, chỉ khác hoa thường, cùng từ loại. `uq_vocab_word_sense` không cho hai thẻ cùng từ và cùng định nghĩa dưới hai từ loại, vì đó là một nghĩa bị gán nhầm từ loại. Ngày 2026-12-22 có 2.906 cặp như vậy do dữ liệu cũ gán noun cho mọi từ. Định nghĩa tạm của từ học viên tự lưu và của crawler không tính là nghĩa. Content agent nối nghĩa trùng vào thẻ sẵn có thay vì tạo thẻ mới, admin nhận 409. Tạo hoặc sửa một từ trong admin không bị chặn vì thiếu bản dịch, nhưng phản hồi liệt kê `missing` và worker dịch nền điền tiếp.

### Chỉ deck tạo thẻ, nguồn tham chiếu chỉ lấp chỗ trống

Gloss đầu tiên của kaikki và wiktionary thường là nghĩa hiếm, cổ hoặc xúc phạm: cafe là "cửa hàng tiện lợi", plumber là "thợ làm chì", gook là từ miệt thị. Ngày 2026-12-22 khoảng một nửa trong 268 thẻ prod chỉ có nguồn tham chiếu mang nghĩa như vậy. Đó chính là các thẻ mà LLM ở bước deck đã đánh dấu keep false, nhưng `--translate` vẫn dịch và nhập vì không biết phán quyết đó. Vì vậy:

- sync_vocabulary chỉ nhập thẻ có dòng trong deck. Ứng viên chỉ đến từ kaikki_reference hoặc wiktionary_reference bị bỏ qua với trạng thái `unreviewed_reference`, không dịch và không ghi. Muốn thêm từ đó thì đưa vào deck qua enrich_vocabulary_deck (bước new có kiểm tra keep). Tra từ mới bằng `--word … --crawl` từ Free Dictionary API vẫn được, vì đó là lựa chọn của biên tập viên.
- `scripts/vocabulary_exclusions.json` liệt kê (word, pos hoặc null cho mọi từ loại, reason) không bao giờ thành thẻ, ở mọi nguồn. `apply` tự thêm vào đây mọi nghĩa bị LLM chấm keep false để lần plan sau không đề xuất lại. Thêm tay khi xóa một thẻ trên prod, nếu không lần nhập sau sẽ tạo lại nó.
- Một dòng deck sửa nghĩa của thẻ đã có trong DB bằng trường `replaces` (định nghĩa tiếng Anh cũ). Sync chỉ thay khi thẻ DB vẫn mang đúng định nghĩa đó. Khi ấy nó xóa các bản dịch và ví dụ của nghĩa cũ rồi ghi bản của dòng deck, nên dòng deck phải đủ mọi trường. Admin đã sửa định nghĩa, hoặc nghĩa mới đã thuộc thẻ khác, thì vẫn báo conflict. Sau khi sync xong có thể bỏ `replaces`.

Lọc theo từ khóa (offensive, obsolete, archaic) không được dùng: kaikki đã bỏ nhãn nghĩa, còn các từ này xuất hiện trong định nghĩa đúng như condone, detestable, obituary.

CSV của bulk-import: `word, part_of_speech, difficulty_level, pronunciation, definition, example, translation (hoặc vi), es, fr, ja, ko, zh, definition_vi, definition_es, definition_fr, definition_ja, definition_ko, definition_zh`.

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
# Ghi danh sách thẻ không được nhập và lý do
python -m scripts.sync_vocabulary --apply --report /tmp/vocab_not_imported.jsonl
# Mỗi đợt tra ngoài nên giới hạn tối đa 100 mục
python -m scripts.sync_vocabulary --offset 0 --limit 20 --crawl --apply
```

Đặt VOCAB_AUDIO_ENABLED=true trong môi trường backend và worker để lấy audio khi lưu nhanh và quét bổ sung 10 mục mỗi 5 phút. Mặc định tắt. Redis giữ vị trí quét và khóa chống chạy trùng. Cần chạy Redis, Celery worker và một Celery Beat. Quét nền bỏ qua cụm có khoảng trắng, gửi từ đơn đến Free Dictionary API và mã bản ghi đến Wikimedia Commons. Lệnh --crawl chủ động tra cả cụm từ. Chỉ lưu URL, IPA và thông tin ghi công. Bản ghi có thể bị chặn theo mạng hoặc thiết bị. App dùng TTS khi phát thất bại.

Dịch nền bật theo mặc định (VOCAB_AUTO_TRANSLATE_ENABLED, đặt false để tắt) và cần GROQ_API_KEY hoặc GROQ_API_KEYS qua cấu hình bí mật. Đổi cờ thì khởi động lại API, worker và beat. Dịch nền sẵn có xử lý từ vừa lưu, thử lại khi bị giới hạn và quét định kỳ 30 phút. Lệnh --translate gọi trực tiếp Groq, tách biệt với cờ dịch nền. Dịch vụ nhận từ, từ loại, định nghĩa và ví dụ. Nếu hết hạn mức, chạy lại sau. Có thể dùng scripts/translate_vocabulary.py cho toàn DB theo hướng dẫn trong tệp. Không dùng --all nếu cần giữ bản dịch biên tập. Tiếng Anh dùng definition, sáu nghĩa ngắn nằm trong translation và sáu định nghĩa dịch nằm trong translation.definitions. Trường ví dụ là translation.examples.

Flutter kiểm tra GET /api/v1/vocabulary/items/revision mỗi 15 giây khi đang xem thư viện. Backend lưu phiên bản trong 3 giây, dựa trên số dòng và tổng thời điểm cập nhật. Khi sửa bằng SQL ngoài ORM phải cập nhật updated_at. Đây là đồng bộ gần thời gian thực. Không có cam kết thời gian hoàn tất dịch hoặc audio. Danh sách cá nhân giữ giới hạn 100 từ, được tải lại khi phiên bản thay đổi hoặc sau khoảng 2 phút để nhận cả các từ vừa được lưu trên thiết bị khác.

## Mở rộng deck

scripts/categorized_words_final.json là nguồn đầu tiên của bước nhập. Mỗi dòng giữ word, phonetic, tags (một chủ đề) và translation gồm en (định nghĩa tiếng Anh), sáu nghĩa ngắn, definitions và examples, cùng cấu trúc với cột translation trong DB. Dòng có pos, level và source thì bước nhập dùng nguyên giá trị đó thay vì đoán lại.

`scripts/enrich_vocabulary_deck.py` bổ sung deck mà không gọi DB hay Groq. `plan` chia việc còn thiếu thành từng lô: new là từ đủ điều kiện từ nguồn khác chưa có trong deck, fix là thẻ có nghĩa ngắn không hợp lệ hoặc ô vi chứa câu tiếng Anh, pos là thẻ chưa xác định được từ loại nên trước đây bị bỏ qua khi nhập, ipa là thẻ chưa có phiên âm. fix nay gồm mọi thẻ thiếu phần nào mà tiêu chuẩn nhập yêu cầu (nghĩa ngắn, định nghĩa dịch, ví dụ). Một LLM bất kỳ trả lời từng tệp prompt theo schema đi kèm. `apply` kiểm tra mọi câu trả lời bằng cùng quy tắc với dịch nền, chỉ thêm từ đủ sáu nghĩa ngắn và không bị đánh dấu keep false, chỉ sửa phần còn thiếu và không ghi đè bản dịch hợp lệ. Chạy lại an toàn, kể cả khi còn thiếu kết quả.

```sh
cd backend-service
python -m scripts.enrich_vocabulary_deck plan /tmp/deck
# Mỗi lô: chạy ở chế độ chỉ đọc, kết quả ghi vào <lô>.result.json
codex exec --sandbox read-only --skip-git-repo-check --output-schema /tmp/deck/schema-new.json \
  -o /tmp/deck/new-000.result.json - < /tmp/deck/new-000.prompt.txt
python -m scripts.enrich_vocabulary_deck apply /tmp/deck
python scripts/vocabulary_sources.py
```

Lô lớn không dùng hạn mức Groq của chat. Sau khi apply, kiểm tra ngẫu nhiên vài chục từ mới trước khi commit, rồi nhập vào DB bằng sync_vocabulary như trên.

### Rà soát nghĩa định kỳ

Đủ trường chưa có nghĩa là đúng nghĩa: browser từng là "người xem lướt", kite là "chim diều hâu". Bước sense hỏi LLM xem định nghĩa của mỗi dòng có phải nghĩa thông dụng nhất cho người học ở từ loại đó không. Nếu không, LLM viết nghĩa thông dụng kèm sáu nghĩa ngắn, định nghĩa dịch và ví dụ trong cùng một lượt. Dòng đã rà mang `sense_checked` (ngày), nên mỗi đợt chỉ nhận dòng chưa rà, nguồn kaikki và wiktionary đi trước. Dòng được thay nghĩa nhận `replaces` là định nghĩa cũ, để sync_vocabulary thay thẻ trong DB. Câu trả lời thiếu bản dịch không được ghi, và dòng đó vẫn chưa rà cho đợt sau.

```sh
cd backend-service
python -m scripts.enrich_vocabulary_deck status                       # việc còn lại theo loại
python -m scripts.enrich_vocabulary_deck plan /tmp/sense --kinds sense --limit 600
# chạy LLM chỉ đọc cho từng lô như trên, rồi:
python -m scripts.enrich_vocabulary_deck apply /tmp/sense
```

Đọc lại mọi dòng có `replaces` mới trước khi commit (`git diff`). LLM vẫn đánh dấu sai một ít (khoảng 1%), ví dụ bearing "ổ bi" là nghĩa đúng. Gặp dòng đánh dấu sai thì khôi phục dòng đó, đặt `sense_checked`, rồi commit. Chạy sync_vocabulary `--apply` trên prod sau mỗi đợt được merge, trước khi rà đợt tiếp theo. Nếu bỏ qua bước này, `replaces` của đợt sau sẽ không còn khớp với DB và các dòng đó báo conflict. Ngày 2026-12-23 đã rà 3.536 dòng, gồm mọi dòng nguồn kaikki, và thay 303 nghĩa. Còn khoảng 6.300 dòng.

## Dữ liệu và kiểm tra

Mỗi từ viết thường có một thẻ ứng viên. Tạm bỏ qua các nghĩa trùng từ gốc và các thẻ chưa xác định được từ loại. Các câu ASCII dài hơn 3 từ trong trường tiếng Việt của bộ Anki được để trống để dịch lại. Chọn nghĩa trên thẻ sẵn có trước, sau đó đối chiếu hồ sơ CEFR và từ điển. Dữ liệu tự động có thể còn sai nghĩa hoặc từ loại. Không tự gán danh từ hoặc A1 khi thiếu. Khi trùng từ và từ loại nhưng khác định nghĩa thật, giữ nguyên thẻ DB và báo conflict để tránh dịch nhầm nghĩa. Khi cùng định nghĩa nhưng khác từ loại, không tạo thẻ mới và báo duplicate_sense. Tải lại nguồn không ghi đè thay đổi do biên tập viên thực hiện. Không nhập bài tập hay câu ví dụ như mục từ riêng.

Xem ai-service/data/ATTRIBUTION.md về CEFR-J, Octanove, Anki và Wiktionary qua Kaikki. Giữ nguồn, thông tin tác giả và điều kiện chia sẻ tương tự khi phân phối. Kiểm tra quyền dùng trước khi phát hành thương mại. Tra cứu trực tuyến qua https://dictionaryapi.dev/ và https://commons.wikimedia.org/. Bản ghi dùng giấy phép riêng của từng tệp.

```sh
# Chỉ dùng PostgreSQL kiểm thử riêng có tên kết thúc bằng _test
python -m pytest tests/test_vocabulary*.py tests/test_translate_vocabulary_script.py -q
cd ../flutter-app
flutter analyze
flutter test test/features/vocabulary test/core/state/paginated_list_controller_test.dart
```

Thử mở thư viện trên máy, chuyển sang tab tất cả từ, lọc theo cấp độ rồi cập nhật một từ trên staging. Kiểm tra danh sách tự tải lại, giữ bộ lọc, chuyển ngôn ngữ và phát thử audio. Kiểm tra mất mạng và đăng xuất khi đang tải.

## Vocabulary import constraints (from CLAUDE.md)

_Moved verbatim from `CLAUDE.md` on 2026-12-24: CLAUDE.md keeps the rule, this keeps the reason. Bracketed numbers are line ranges of `CLAUDE.md` at commit `c7bb6abf`._

[42-42]

- `VocabularyItem`: unique `(lower(word), part_of_speech)` and `(lower(word), md5(definition))` (placeholders excluded): one sense = one card, whatever its label. Bulk imports (sync_vocabulary, admin bulk-import) go through `vocabulary_import_gate.import_gaps`: complete (POS, level, IPA, definition, example, 6 glosses + 6 translated definitions) or not written, with a warning. Only deck rows (`scripts/categorized_words_final.json`) create cards: a kaikki/wiktionary-only candidate is `unreviewed_reference` (their first gloss was the rare or slur sense for ~half of 268 prod cards on 2026-12-22). A word deleted on prod must also go into `scripts/vocabulary_exclusions.json`, or the next import recreates it; a deck row fixes a DB sense only through `replaces` (the old definition). Senses are reviewed in rounds (`enrich_vocabulary_deck status` / `plan --kinds sense`, rows marked `sense_checked`); run `sync_vocabulary --apply` on prod after each merged round, before the next.
