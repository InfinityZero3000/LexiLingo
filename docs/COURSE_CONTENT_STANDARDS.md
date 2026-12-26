# Chuẩn nội dung khoá học LexiLingo

Tài liệu này ghi **những gì code thực sự kiểm tra** khi một khoá học, unit, lesson
hay bài tập được tạo — dù do AI sinh hay soạn tay — cùng nguồn dữ liệu, giấy phép
và khung chuẩn mà nội dung dựa vào. Cơ sở sư phạm (vì sao lesson phải có bài sản
sinh ngôn ngữ, can-do, ôn tập giãn cách…) nằm ở
[course_learning_methodology.md](course_learning_methodology.md).

Quy ước: **Bắt buộc** = code từ chối (422/409/lỗi chặn). **Cảnh báo** = hiện cho
admin nhưng không chặn. **Báo cáo** = chỉ đo và in ra.

---

## 1. Khung khoá học

```
Course ── level (A1–C2), skill, is_published
  └─ Unit ── order_index
       └─ Lesson ── title, skill, outcome (can-do), content.exercises[]
            └─ Exercise ── id, type, ui_type, question, options, correct_answer, explanation
```

| Thành phần | Quy định | Mức |
|---|---|---|
| Course.level | Một trong A1, A2, B1, B2, C1, C2 (CEFR) | Bắt buộc (content agent) |
| Lesson chơi được | `content.exercises` không rỗng; dùng `Lesson.exercise_count`, không dùng `total_exercises` | Bắt buộc (learner endpoint 409, cổng publish) |
| Lesson đa dạng | ≥ 3 `ui_type` khác nhau, ≥ 1 bài **sản sinh** (gõ/viết/nói), không có câu hỏi chung chung kiểu "Match the words with their meanings" | Bắt buộc với bài AI sinh (`lesson_is_varied`, `policies.PRODUCTION_UI_TYPES`) |
| Lesson.skill / Course.skill | Nhãn kỹ năng; điểm kỹ năng của người học lấy từ nhãn này (`resolve_lesson_skill`) | Báo cáo khi lệch với bài thật (`--balance`) |
| Lesson.outcome | Câu can-do dạng "You can …" (theo CEFR Companion Volume) | Báo cáo tỉ lệ có (`--balance`); chưa bắt buộc |
| Độ khó văn bản | Từ vựng phải hợp cấp độ khai báo | Báo cáo (`--level-fit`), xem §5 |

Bài sản sinh (`PRODUCTION_UI_TYPES`): `fill_in_the_blank` (gõ, không lựa chọn),
`dictation`, `grammar_correction`, `short_writing_answer`, `dialogue_completion`,
`speaking_repeat`, `pronunciation_practice`. Lý do: chỉ chọn đáp án là chưa đủ
(Swain, Output Hypothesis).

### Đề IELTS Reading (`IeltsTest`, không phải khoá học)

Đề sinh bằng `scripts/generate_ielts_paper.py`, luật ở `app/services/ielts_paper_builder.py`:

- 40 câu, 3 passage, mỗi passage 700–900 từ.
- Blueprint 13 + 13 + 14: True/False/Not Given, sentence completion (giới hạn số từ),
  multiple choice, matching headings, summary completion.
- Passage chỉ lấy từ manifest đã ghim (`scripts/ielts_passage_manifest.json`).
- Mỗi câu qua lượt giải mù: phải ra cùng đáp án **và** trích được bằng chứng có thật
  trong passage. Dưới 40 câu sống sót thì đề bị từ chối.
- Đề vào `is_published=false`, kèm `provenance`. Cổng publish kiểm tra provenance.

> Các **khoá** tên IELTS trong `content/courses/` không theo format IELTS thật
> (passage 41–136 từ, không có nhóm TFNG/headings). Xem §9.

---

## 2. Khung chuẩn tham chiếu

| Chuẩn | Dùng cho | Code có kiểm không |
|---|---|---|
| **CEFR** (Council of Europe 2001; Companion Volume 2020) | Cấp độ A1–C2 của khoá, từ vựng, bài thi; mục tiêu can-do | Nhãn hợp lệ: **có**. Văn bản khớp cấp độ: **báo cáo** (§5) |
| **CEFR-J Wordlist 1.5** (Tono, TUFS) | Cấp độ từ A1–B2; content agent chọn từ mục tiêu theo `declared_cefr` | **Có** khi chọn từ (`plan_curriculum`, `require_labelled_source`) |
| **Octanove Vocabulary Profile C1/C2 1.0** | Cấp độ từ C1–C2 | Dùng trong bảng đo (§5) |
| **CEFR-J Grammar Profile 20180315** | Cấp độ điểm ngữ pháp | **Chưa dùng** (dữ liệu có, chưa nối) |
| **Định dạng IELTS Academic Reading** | Đề `IeltsTest` | **Có**, đầy đủ (§1) |
| **IELTS band descriptors** | Chấm bài Writing/Speaking của người học (`ielts_grader.py`) | Có, khi chấm; không áp lên nội dung khoá |
| GSE (Pearson), English Vocabulary Profile (Cambridge) | — | **Không dùng.** Không có giấy phép; đừng ghi tên chúng trong tài liệu marketing |
| Academic Word List | — | Chỉ xuất hiện trong tag seed |

---

## 3. Nguồn dữ liệu và giấy phép

| Nguồn | Vai trò | Giấy phép trong code | Ghi chú |
|---|---|---|---|
| CEFR-J Wordlist + Grammar Profile | Nhãn CEFR cho từ (seed) | `LicenseRef-CEFR-J-Commercial` | README của `ai-service/data/lexicon/` ghi "miễn phí cho nghiên cứu và thương mại nếu trích dẫn"; ETL vẫn để chưa ghim. **Cần xác nhận lại điều khoản trước khi phân phối dữ liệu gốc.** Chỉ dùng để đo, không trả từ điển ra API |
| Octanove C1/C2 | Nhãn CEFR C1–C2 | CC BY-SA 4.0 | Share-alike |
| Open English WordNet 2025 (OEWN) | Bổ sung định nghĩa, ví dụ (reference, không chọn từ) | CC BY 4.0 | Ghi công đi theo `lineage.enrichment` và manifest |
| CMUdict | Phát âm → IPA | `LicenseRef-CMUdict` (BSD-style) | Giữ dấu nhấn (`AH0`/`AH1`) |
| Tatoeba | Câu ví dụ | CC BY 2.0 FR | |
| Wikidata | Chủ đề | CC0 1.0 | |
| LibriSpeech, Common Voice | Audio | CC BY 4.0 / CC0 | |
| Upload của admin | Nguồn seed có nhãn | `LicenseRef-Admin-Owned` | |
| Passage IELTS | Wikipedia (theo `oldid`), Gutenberg, trang `.gov` | CC BY-SA 4.0 (5), Public Domain (1), US Gov Public Domain (1) | Câu hỏi do LLM viết; passage không bị sửa |
| Nội dung LLM sinh | Bài tập, mission | `LicenseRef-Generated` | Groq `qwen/qwen3.8-27b` → Gemini → template |

Quy tắc ETL: một dataset chỉ bật khi **cả** version **và** sha256 đã ghim; nguồn
`reference` không bao giờ tự chọn từ, chỉ lấp trường còn thiếu. Chi tiết ở CLAUDE.md
mục "Content ETL / Crawl".

---

Danh sách từ CEFR-J (`ai-service/data/lexicon/cefr_vocabulary.jsonl`) có giấy phép thương mại: chỉ ai-service đọc nó, backend gửi từ + số lần và nhận lại **chỉ số đếm theo cấp**, không route nào trả cặp từ -> cấp, và không được sao chép vào backend.

## 4. Ràng buộc từng dạng bài tập

Một hàm cho mọi đường ghi: `exercise_shape_problems` (`backend-service/app/models/course.py`).
`@validates("content")` tự suy `type` từ `ui_type`, vì bộ chấm chọn luật theo `type`.

| ui_type | Ràng buộc |
|---|---|
| Mọi dạng | `question` không rỗng; `correct_answer` không rỗng (trừ `short_writing_answer`); `ui_type` phải biết |
| `multiple_choice`, `collocation_choice`, `translation_choice`, `listen_and_choose`, `reading_comprehension`, `vocabulary_flashcard` | ≥ 2 lựa chọn; đáp án nằm trong lựa chọn; **không có hai lựa chọn trùng nhau** sau khi bỏ hoa/thường, khoảng trắng, dấu câu cuối |
| `image_based_choice` | Như trên + bắt buộc `image_url`. Chưa có pipeline ảnh → generator không được sinh dạng này |
| `true_or_false` | Đáp án là `True` hoặc `False` |
| `match_word_to_meaning`, `categorization`, `cognitive_fluidity` | `options` = mọi key rồi mọi value (≥ 2 cặp, ≥ 4 option); `correct_answer` = `"k1:v1, k2:v2"`, **ngăn cách bằng `", "`** |
| `arrange_the_sentence` | `options` là đúng các từ của câu đáp án (đã xáo); đáp án không bao giờ là một option |
| `fill_in_the_blank`, `dialogue_completion`, `grammar_correction` có option | Đáp án nằm trong option, không trùng option; `dialogue_completion` không option phải có `{blank}` |
| `short_writing_answer` | Câu dịch phải có đáp án mẫu; đáp án mẫu đúng ngôn ngữ đề yêu cầu; câu Đúng/Sai → `true_or_false`; câu hỏi "chọn/which … best" hoặc có lựa chọn → `multiple_choice` |

Chấm `short_writing_answer` (`app/core/free_form_writing.py`): đúng ngôn ngữ đích, là
chữ thật (không phải gõ bừa), không phải câu đệm ("ok", "idk"); câu dịch có trích
nguồn thì phải trùng ≥ 65% từ (token F1) với đáp án mẫu. Đáp án chưa chấm chắc được
thì không thành bằng chứng cho lịch ôn tập.

Sửa tự động: `retype_misused_writing` chuyển các bài viết dùng sai dạng sang
`multiple_choice` / `true_or_false` / `fill_in_the_blank`; mọi đường ghi chạy nó trước
khi kiểm tra.

---

## 5. Xác thực đáp án và đo cấp độ

Content agent dùng bản `blind-answer-v2`: kiểm thêm dạng ghép cặp và `arrange_the_sentence`,
hỏi lại câu model bỏ sót, và ghi cờ "không tự nhiên / quá cấp / lạc chủ đề" cho người duyệt.
Đường admin AI draft và script batch của backend dùng `blind-answer-v1` dưới đây.

### 5.1 Lượt giải mù (blind answer, `blind-answer-v1`)

Sau khi LLM sinh bài, một lượt gọi thứ hai giải từng câu **không thấy đáp án và lời
giải thích**, lựa chọn giữ nguyên thứ tự. Câu nào model chọn khác đáp án đã lưu (hoặc
trả -1: không có / nhiều hơn một đáp án đúng) bị loại.

- **Được kiểm:** mọi bài có ≥ 2 lựa chọn và đáp án nằm trong đó: `multiple_choice`,
  `true_or_false`, `translation_choice`, `collocation_choice`, `vocabulary_flashcard`,
  `reading_comprehension`, và `fill_in_the_blank`/`dialogue_completion`/
  `grammar_correction` có lựa chọn.
- **Không kiểm, và vì sao:** `short_writing_answer` (nhiều cách viết đúng),
  `speaking_repeat`/`pronunciation_practice` (chấm bằng độ giống), dạng ghép cặp và
  `arrange_the_sentence` (không có một lựa chọn để chọn), `listen_and_choose` (đáp án
  là âm thanh app đọc), bài gõ không lựa chọn.
- **Còn < 3 bài hoặc mất bài sản sinh** → coi như lần sinh hỏng, sinh lại; hết lượt thì
  không ghi đè gì.
- **Lượt kiểm lỗi** (mạng, JSON hỏng; đã thử lại 1 lần): script batch **dừng**; admin
  nhận bản nháp với `verification.status = "unverified"` để tự duyệt.
- Kết quả lưu vào `content.verification` (`method`, `checked`, `agreed`, `dropped`),
  và trả về cho admin trong `POST /admin/lessons/{id}/generate-exercises`.

Áp dụng ở: content agent (ai-service `content_agent/verification.py`), admin AI draft
và `scripts/generate_exercises_ai.py` (backend `exercise_generation.verify_exercises`).

Giới hạn: người giải là cùng một model, nên lỗi kiến thức chung của model không bị bắt.
Đây là lưới lọc đáp án sai/mơ hồ, không thay người duyệt.

### 5.3 Luật viết câu hỏi (`item-rules-v3`, `content_agent/item_rules.py`)

Phần máy kiểm được của Haladyna, Downing và Rodriguez (2002) cộng luật riêng của app.

| Chặn | Cảnh báo (người duyệt xác nhận) |
|---|---|
| Không đủ 3–4 phương án, phương án trùng, không có đúng 1 đáp án | Đáp án dài hơn hẳn các phương án khác |
| "All/none of the above", "both A and B" | "always"/"never" ở phương án sai |
| "a/an {blank}" lộ đáp án; đáp án viết sẵn trong câu hỏi | Câu hỏi phủ định (NOT, EXCEPT) |
| Câu quá dài so với cấp; quá 2 từ trên cấp (đoạn đọc: 4) | Hơn 3 từ ngoài danh sách |
| Bài viết có `{blank}`; câu không chứa từ nào của bài (chỉ content agent) | |
| Còn chỗ giữ chỗ trong ngoặc nhọn khác `{blank}` | |
| Câu điền gõ tay không có phương án và không gợi ý chữ đầu (qua `content-lint`) | |
| Câu sửa lỗi gõ tay không nói đổi từ hay thì nào (ví dụ "Change 'has' to the correct form", "Remove one word"), qua `content-lint` (`item-rules-v3`) | |
| Đề viết (`short_writing_answer`) không nói "in English" (luật `item-rules-v3`); bộ chấm chỉ nhận tiếng Anh | |

- Content agent chạy luật lên câu model viết và sinh lại câu bị chặn (tối đa 2 lần).
- Backend gọi `/internal/content-lint` (`AI_ADMIN_API_KEY`) cho admin AI draft, script batch
  và cổng publish. Chỉ xét dạng chọn và `short_writing_answer`; bài gõ không phương án được
  chấp nhận. Lý do trả về chỉ có số đếm, không nêu từ.
- Không bắt được: hai phương án cùng đúng về nghĩa, câu sai kiến thức. Lượt giải mù cùng model
  cũng hay bỏ sót, nên người duyệt là lớp bắt buộc.

### 5.2 Đo cấp độ CEFR (`app/services/cefr_level_fit.py`, báo cáo)

Tách từ nội dung của `question`, `options`, `correct_answer` (bỏ đoạn tiếng Việt, bỏ
`explanation`), tra cấp độ thấp nhất của từ trong lexicon, rồi:

| Kết luận | Điều kiện (hằng số trong module) |
|---|---|
| `unknown` | < 30 từ tra được (`MIN_LISTED_WORDS`) |
| `too_hard` | > 15% từ tra được nằm **trên** cấp khai báo (`TOO_HARD_ABOVE_SHARE`) |
| `too_easy` | Chỉ từ B2 trở lên: < 10% từ ở mức cấp khai báo − 1 trở lên (`TOO_EASY_MIN_NEAR_SHARE`) |
| `fits` | Còn lại |

Lexicon: bảng `vocabulary_items` trên DB (endpoint và audit), hoặc file
`ai-service/data/lexicon/cefr_vocabulary.jsonl` (script offline). Từ không có trong
lexicon được đếm riêng, không tính là khó. Ngưỡng mới hiệu chỉnh trên 15 khoá trong
repo — **chưa đủ để chặn publish**.

---

## 6. Cổng publish và các đường ghi

Một chốt duy nhất: `content_evidence.course_readiness` (mọi đường publish đi qua
`publish_if_ready` hoặc `PUT /admin/courses/{id}`). Nó chạy khi chuyển draft → published
và trả về các kiểm tra sau; mỗi lần publish ghi một `CoursePublishRecord` (báo cáo cổng,
override, hash từng lesson).

| Kiểm tra | Chặn khi | Override |
|---|---|---|
| `playable` | khoá không có lesson, lesson không có bài, bài sai dạng (§4) | Không |
| `review` | lesson chưa `approved`/`legacy`, hoặc nội dung đã đổi sau khi duyệt (hash cả `content` trừ `SERVER_KEYS`) | Không |
| `ai_evidence` | lesson AI (có `provenance` lưu) thiếu generator, model, prompt version, hoặc đáp án trắc nghiệm chưa `verified`/`edited` | Không |
| `ai_evidence_legacy` | như trên nhưng provenance chỉ suy ra từ `generated_by`/`generation_mode` (lesson cũ) | Có, lý do >= 20 ký tự |
| `ai_outcome` | lesson AI không có outcome "You can ..." | Không |
| `source_licence` | nguồn content agent thiếu giấy phép/ghi công | Không |
| `level_fit` | từ vựng không khớp cấp khai báo (§5.2); đo bởi ai-service (`/internal/cefr-profile`), nếu không gọi được thì `unknown` kèm lý do "level service unavailable" | Có, lý do >= 20 ký tự |
| `item_quality` | bài tập của lesson AI vi phạm luật §5.3; không gọi được ai-service hoặc khoá thiếu cấp CEFR thì báo `unknown` | Có, lý do >= 20 ký tự |

Duyệt lesson (`POST /admin/lessons/{id}/review`): mỗi bài có cờ
(`provenance.verification.flags`) phải được gửi trong `acknowledged_exercise_ids`, thiếu thì
409 `unacknowledged_flags`. Sửa một bài thì cờ của bài đó bị xoá.

Provenance (`Lesson.content["provenance"]`) do server ghi, client không giả được:
`{origin, generator, model, prompt_version, generated_at, source_job_id, verification
{method, status, exercises{id -> verified|unverifiable|dropped|edited}}, human_edited}`.
Một bài chỉ là `verified` khi nhà sản xuất (content agent hoặc `verify_exercises`) tự khai
trong map từng bài; bài không được nêu là `unverifiable`. Khoá đã publish không nhận nội
dung AI mới (409): gỡ publish trước.

| Đường ghi | Kiểm dạng (§4) | Giải mù (§5.1) | Ghi nguồn gốc | Người duyệt |
|---|---|---|---|---|
| Content agent (`/admin/content-agent`) | `validate_artifact` + 422 khi sửa record | Có, map từng bài | `content.provenance` (model, prompt_version, nguồn), `ContentProvenance` mỗi lesson, cảnh báo `LESSON_TEMPLATE_FALLBACK`/`LESSON_UNVERIFIED`/`LESSON_NO_MODE` lưu vào `job.warnings` | Lesson vào `needs_review`; admin duyệt từng lesson rồi publish ở panel Duyệt & xuất bản |
| Admin sửa lesson (`PUT /admin/lessons/{id}`, `/content`) | 422 nêu tên bài | — | Giữ provenance cũ, đánh `human_edited`; bài AI nguyên bản (khớp hash với bản nháp server giữ) giữ origin `ai_admin_draft`, bài đã sửa là `edited` | Duyệt lại sau mỗi thay đổi |
| Admin AI draft (`generate-exercises`) | `sanitize_exercises` | Có | `LessonGenerationDraft` (24h, dùng một lần; lưu lần hai: 409) | Admin bấm lưu rồi duyệt |
| `scripts/generate_exercises_ai.py`, `regenerate_ielts_exercises.py` | `sanitize_exercises` | Có | provenance `ai_batch`; luôn bỏ qua khoá đã publish | Duyệt rồi publish |
| `content/courses/*.json` + `import_course_content.py` | CI | — | origin `import`; cột review trong file bị bỏ qua, export không xuất | Qua cổng; `--restore-published --reason` chỉ cho khoá còn thiếu trong DB |
| Seed (`admin_seed_service`) | cổng | — | origin `seed` | Dev: `publish=True` đi qua publish record với override `seed`, bị từ chối khi `APP_ENV=production` |
| Đề IELTS | `validate_paper` | Có (kèm bằng chứng) | `provenance` đầy đủ | Cổng publish IELTS |

Khi LLM lỗi, content agent rơi về **template** soạn sẵn (`generator: "deterministic"`, model
rỗng). Lesson template vẫn phải được duyệt từng bài trước khi publish.

`audit_course_content.py --evidence` và `GET /admin/content-evidence/summary` đếm lesson theo
`legacy`/`needs_review`/`approved` và lesson AI thiếu bằng chứng, theo từng khoá.

---

## 7. Checklist trước khi publish

Áp dụng cho cả khoá AI sinh và khoá soạn tay.

- [ ] `audit_course_content.py` báo **0** bài sai dạng
- [ ] Mọi lesson có ≥ 3 dạng bài và ≥ 1 bài sản sinh
- [ ] Panel Duyệt & xuất bản: mọi kiểm tra đạt; mọi lesson `approved` (hoặc `legacy`)
- [ ] Lesson AI sinh: provenance có model + prompt version, đáp án `verified`; không còn
      cảnh báo `LESSON_UNVERIFIED`; override chỉ khi có lý do thật (được lưu vĩnh viễn)
- [ ] Lesson `generation_mode: "template"` đã được người đọc lại hoặc sinh lại
- [ ] `--level-fit` của khoá là `fits` (hoặc lệch có lý do, ghi vào mô tả khoá)
- [ ] `--balance`: `Course.skill` khớp kỹ năng bài tập thật đo; mỗi unit có bài sản sinh
- [ ] Lesson có `outcome` dạng "You can …" (khuyến nghị; chưa bắt buộc)
- [ ] Bài trắc nghiệm: phương án nhiễu **sai rõ ràng**, không có hai phương án cùng đúng
      về nghĩa (code chỉ bắt trùng chữ — ví dụ "couldn't care less" và "could not care
      less" phải do người phát hiện)
- [ ] Nguồn ngoài (passage, câu ví dụ) có trong bảng §3 và ghi công đúng

---

## 8. Lệnh vận hành

```bash
cd backend-service
venv/bin/python3 scripts/audit_course_content.py                    # báo cáo dạng bài + khoá không chơi được
venv/bin/python3 scripts/audit_course_content.py --fix-unplayable   # sửa tự động những gì sửa được
venv/bin/python3 scripts/audit_course_content.py --level-fit --balance   # chỉ báo cáo CEFR + cân bằng
venv/bin/python3 scripts/report_content_level_fit.py \
    --courses content/courses --lexicon ../ai-service/data/lexicon/cefr_vocabulary.jsonl  # không cần DB
venv/bin/python3 scripts/generate_exercises_ai.py --regenerate       # sinh lại bài yếu (bỏ qua khoá đã publish)
```

API cho admin: `GET /api/v1/admin/courses/{id}/quality` → `level_fit` + `balance` (quyền
`courses:read`; chỉ trả tỉ lệ, không trả từ điển).

Trên prod, chạy trong container: `docker exec lexilingo-backend-service python scripts/…`.
Trước mọi lệnh `--fix-*`, dump bảng `lessons` vào `.deploy/`.

---

## 9. Hiện trạng và việc còn mở (2026-11-28)

Đo trên 15 khoá trong repo (lexicon CEFR-J + Octanove):

| Khoá | Khai báo | Kết luận | Ghi chú |
|---|---|---|---|
| Advanced English Mastery | C2 | too_easy | 67% từ A1/A2, chỉ ~4% C1/C2 |
| IELTS Foundation Band 3–4 | A1 | too_hard | 42% từ trên A1; band 3–4 tương đương khoảng A2. **Đã viết lại 2026-12-19: 7% (fits)**, xem §10 |
| IELTS Starter 4–5 | A2 | too_hard | 20% từ trên A2; band 4–5 khoảng B1 |
| Daily Vocabulary Starter, English Grammar Foundations | A1 | too_hard (sát ngưỡng) | Từ mục tiêu như tên người trong gia đình được CEFR-J xếp trên A1 |
| 10 khoá còn lại | | fits | |

Các điểm còn mở:

1. **Gắn lại nhãn cấp độ** cho 3 khoá trên, hoặc sinh lại nội dung cho đúng cấp — thay
   đổi dữ liệu prod, cần quyết định.
2. **Khoá IELTS không theo format IELTS**: đổi tên thành "IELTS-style practice" hoặc
   dẫn người học sang đề `IeltsTest` thật. Listening chưa có bộ sinh.
3. **Lesson có `outcome`: 3/266 (prod 2026-12-18)** — `scripts/backfill_course_labels.py --outcomes` đề xuất, đọc báo cáo trước khi `--write`.
4. **6 khoá có `Course.skill` lệch** kỹ năng bài tập thật (ví dụ Everyday English
   khai báo speaking nhưng không có bài nói).
5. **Trạng thái duyệt theo lesson đã có** (`review_status`). Prod 2026-12-18: 262 `legacy`,
   4 `needs_review`, 0 `approved`, 0 bản ghi xuất bản — chưa khoá nào đi qua cổng mới. Duyệt
   hàng loạt: `POST /admin/courses/{id}/lessons/review-bulk` (bài có cờ vẫn duyệt từng câu).
6. **Content agent gửi `reasoning_effort: "none"`** cho qwen, ngược với ghi chú "generation
   giữ reasoning" trong CLAUDE.md; lượt giải mù dùng chung cấu hình nên có thể kém chính
   xác hơn mức có thể.
7. **Ngưỡng CEFR chưa đủ dữ liệu để thành cổng chặn**; lexicon trên prod chỉ lớn bằng bảng
   `vocabulary_items`, khoá ít từ trùng sẽ ra `unknown`.
8. **CEFR-J Grammar Profile** (500 điểm ngữ pháp) chưa được dùng để kiểm cấp độ ngữ pháp.
9. **15 khoá lớn có bản JSON trong `backend-service/content/courses/`** (không phải "chỉ có
   trên DB"); sau khi bù nhãn trên prod, xuất lại bằng `export_course_content.py` để repo
   khớp. Concept coverage prod 2026-12-18: 2,0% (23/1.151, chỉ khoá do content agent tạo).

---

## 10. Viết lại khoá cũ (từ 2026-12-19)

Review 1.341 bài của 16 khoá cũ (codex, rubric theo từng dạng bài): chỉ 35% đạt. Khoá có tỉ lệ
đạt dưới ~50% được **viết lại cả khoá, không vá từng câu**; tên bài, unit, nhãn `skill` và
outcome "You can …" giữ nguyên, chỉ thay nội dung câu. Mỗi khoá phải qua 5 thước trước khi bài
nào được `approved`:

| # | Thước | Ngưỡng | Đo bằng |
|---|---|---|---|
| G1 | Dạng bài | 0 lỗi `exercise_shape_problems`; mỗi bài ≥ 3 dạng, ≥ 1 câu sản sinh | script, trước khi ghi |
| G2 | Đúng cấp | luật `item_rules` (đề, đoạn đọc, từ trên cấp, gợi ý chữ cho câu gõ) không cảnh báo; `level_fit` ≤ 15% | `/internal/content-lint`, `/internal/cefr-profile` |
| G3 | Một đáp án đúng | lượt giải mù khớp 100% câu trắc nghiệm ở **phiên bản hiện tại** của câu; câu sửa sau lượt đó giải mù lại | reviewer độc lập, không thấy khoá |
| G4 | Rubric từng câu | KEY / TF / GAP / MATCH / ARRANGE / WRITING / EXPLANATION / LEVEL; lặp đến khi 0 lỗi, tối đa 3 vòng rồi báo cáo | reviewer độc lập |
| G5 | Cổng xuất bản | cả 8 kiểm tra của `course_readiness` đạt, không waiver | `course_readiness` |

Quy tắc: dấu `verified` chỉ ghi sau lượt giải mù có thật và chỉ cho câu giải mù khớp (câu
`listen_and_choose` là âm thanh nên không giải mù được); `reviewed_by` để trống nghĩa là duyệt
bằng AI và phải nói rõ khi báo cáo; mọi lần ghi prod có bản sao lưu trong `.deploy/` và script
chạy lại được. Cấp A1 đo được: dùng từ trong bảng CEFR, đề ≤ 20 từ, đoạn đọc ≤ 60 từ (tính cả câu hỏi).

Kết quả đến nay:

| Khoá | Tỉ lệ đạt trước | Sau | Reviewer |
|---|---|---|---|
| IELTS Writing Mastery (B1) | 10% | 120 câu viết lại, `level_fit` 3,9%, 8/8 kiểm tra cổng đạt | AI (tác giả) duyệt; giải mù độc lập 56/58 khớp, 2 câu `MULTI` đã sửa và giải mù lại |
| IELTS Preparation (B1) | 13% | 150 câu viết lại, `level_fit` 3,7%, 8/8 kiểm tra cổng đạt | AI (tác giả) duyệt; giải mù độc lập 85/86 khớp, 1 câu đã sửa và giải mù lại |
| IELTS Foundation (A1) | 20% | 141 câu viết lại, `level_fit` 6,8%, 8/8 kiểm tra cổng đạt | codex 4 vòng, giải mù 67/67 khớp |
| IELTS General Training (B2) | 21% | 87 câu viết lại, `level_fit` fits, 8/8 kiểm tra cổng đạt | codex 3 vòng + 1 lượt nhỏ (68/87 → 62/68 → 22/24 → 11/12), giải mù 51/51 khớp sau khi sửa 3 câu `MULTI` |
| IELTS Academic (C1) | 31% | 151 câu viết lại, `level_fit` fits (≥ 10% từ B2+), 8/8 kiểm tra cổng đạt | codex trên **bản nháp** (4 vòng), giải mù 80/80 khớp; prod chỉ ghi một lần |
| IELTS Starter (A2) | 39% | 125 câu viết lại, `level_fit` 4,6% (trước 19,7%), 8/8 kiểm tra cổng đạt | codex trên bản nháp (3 vòng), giải mù 61/61 khớp |
| English for Beginners (A1) | 59% | 120 câu viết lại, `level_fit` 5,1%, 8/8 kiểm tra cổng đạt | codex trên bản nháp (3 vòng: 99 → 118 → 120/120 sau sửa), giải mù 56/56 khớp |
| Everyday English (A2) | 46% | 120 câu viết lại, `level_fit` 3,5%, 8/8 kiểm tra cổng đạt | codex trên bản nháp (3 vòng: 98 → 114 → sửa nốt), giải mù 62/62 khớp |
| Pre-Intermediate English (B1) | legacy | 90 câu viết lại, `level_fit` 2,4%, 8/8 kiểm tra cổng đạt | codex trên bản nháp (rubric A1 dùng nhầm ở vòng đầu, bỏ; rồi 2 vòng B1: 53/54 + 26/30), giải mù 48/48 khớp |
| Upper-Intermediate English (B2) | legacy | 90 câu viết lại, `level_fit` 0,3%, 8/8 kiểm tra cổng đạt | codex trên bản nháp (4 vòng: 41/54 + 31/36 → 47/54 + 33/36 → 51/54 + 35/36 → sửa nốt), giải mù 54/54 khớp |
| Business English Professional (B2) | legacy | 90 câu viết lại, `level_fit` 0,6%, 8/8 kiểm tra cổng đạt | codex trên bản nháp (3 vòng: 68/90 → 86/90 → sửa nốt), giải mù 56/56 khớp |
| Advanced English Mastery (C2) | legacy | 90 câu viết lại, `level_fit` fits (11,5% từ C1 trở lên; bản đầu chỉ 2,5%), 8/8 kiểm tra cổng đạt | codex trên bản nháp (3 vòng: 67/90 → 81/90 → sửa nốt), giải mù 67/67 khớp |
| English Grammar Foundations (A1) | `level_fit` too_hard | 12 câu viết lại (2 bài), `level_fit` 4,9%, 8/8 kiểm tra cổng đạt | codex 2 vòng, giải mù 7/7 khớp |

Quy trình từ Academic: review và giải mù chạy trên **file nháp**, sửa đến khi sạch rồi mới ghi prod
một lần (ghi nhiều lần làm mọi bài về `needs_review` mỗi vòng). Lỗi hay gặp, nên tránh ngay từ khi viết:
câu sửa lỗi gõ tay phải nói đổi từ hoặc thì nào (luật `item-rules-v3`), câu điền từ phải có ngữ cảnh loại
được đáp án thứ hai, câu đúng/sai không cần kiến thức ngoài đề, một phương án nhiễu dài ≥ 2/3 đáp án đúng,
khóa C1 cần ≥ 10% từ B2 trở lên (đoạn đọc lặp theo từng câu nên nâng đoạn đọc là hiệu quả nhất).
32 câu sửa lỗi của Writing Mastery và Preparation đã được thêm chỉ dẫn; 7 bài `needs_review` ở ba khóa nhỏ đã
review lại và duyệt.

Sau đợt này không còn bài `legacy`: 281 bài `approved`, cả 19 khoá đã xuất bản qua 8/8 kiểm tra `course_readiness`
(`audit_course_content.py`: "fully playable"). Mọi khoá đều do AI duyệt (`reviewed_by` trống); chưa có người đọc lại.

Khóa C2 cần đoạn đọc dày từ C1/C2 (từ điển CEFR chỉ khớp dạng gốc: `critic` có, `critics` không), nên khi
viết ở cấp này hãy dùng dạng gốc và đo `near_or_above_share` bằng chạy thử `course_level_fit_remote` trước khi ghi.

Lỗi lặp lại nhiều nhất: đề viết thiếu "In English" (nay luật `item-rules-v3` chặn; 8 đề cũ đã được thêm), lời giải
thích dạng "X is plural" không đặt trong dấu nháy, câu điền từ không loại được đáp án thứ hai, câu sắp xếp có hai thứ tự tự nhiên.

### 10.1 Kiểm tra âm thanh (2026-12-20)

102 câu `dictation` / `listen_and_choose` của 9 khoá viết lại được tổng hợp bằng Piper (`en_US-lessac-medium`, 22 kHz,
dài 0,8–3,7 s, không lỗi), rồi nhận dạng lại bằng Whisper `base.en`: 75/102 khớp từng chữ; 27 câu còn lại chỉ lệch
chuẩn hoá (số "9" thay "nine", "$12", "I'm" thay "I am") và hai chỗ Whisper nghe nhầm ("leaves" → "leads",
"farming" → "forming"). Chưa ai nghe thử bằng tai. Hệ quả cho người học: bộ chấm gõ tay (`_answers_match`) chỉ bỏ dấu
câu, hoa/thường và dấu gạch nối, **không đổi số sang chữ và không mở rộng dạng rút gọn**, nên đề dictation phải ghi
"Write numbers as words" (đã có) và không dùng dạng rút gọn trong đáp án.

### 10.2 Vì sao nói và viết không có điểm

Là quyết định đã ghi (CLAUDE.md, `UNMEASURED_SKILLS`): không có gì trên máy chủ chấm nói hay viết khách quan, nên không
ghi điểm kỹ năng. Nói (`speaking_repeat`, `pronunciation_practice`) chấm độ giống văn bản đã nhận dạng (ngưỡng 0,85)
và chỉ tính hoạt động; STT trên prod đang tắt (`STT_ENABLED=false`). Viết tự do (`short_writing_answer`) qua
`grade_free_form`: chỉ kiểm tra là tiếng Anh, có mang nghĩa mẫu hay dùng từ được nêu, và không ghi `concept_id`. Đổi
điều này là quyết định sản phẩm, không phải sửa lỗi.

## 11. Ngân hàng câu hỏi của bài thi lên cấp (`question_bank`, từ 2026-12-24)

Bài thi lên cấp (`level_exam_service`) rút câu từ `question_bank`. Mỗi cấp cần ít nhất `MIN_SECTION_POOL` (15) câu dùng được thì
mới có phần thi cấp đó (14 câu → cấp đó vắng mặt, kể cả cấp trên nó). Một phần thi lấy 5 câu; pool 15 = ba phần thi, vì đáp án của
phần trượt được hiện, pool nhỏ hơn sẽ bị học thuộc sau hai lần chờ 24 giờ (15 cũng là pool nhỏ nhất trên prod, C1, 2026-12-24).
Khi `TestExam` đã publish có danh sách `question_ids` đủ lớn, pool là các id đó **cộng mọi câu AI đã duyệt** của cấp ấy (duyệt chính
là bước tuyển chọn); thiếu quy tắc này thì câu A2–B2 mới duyệt không bao giờ được rút trên prod. Mục tiêu số câu `is_active` mỗi cấp: A2/B1/B2 40, C1/C2 60 (A1 không bao giờ được rút vì chỉ có cấp trên cấp chứng nhận).

**Hai loại hàng, một cổng.** Câu admin tạo tay hoặc seed có `review_state = NULL` và chạy như cũ. Câu từ bulk import CSV
(`POST /admin/questions/bulk-import`) vào hàng đợi như câu AI: `is_active=false`, `review_state="needs_review"`,
`provenance.origin = "csv_import"`, vì một file có thể chứa câu do model viết mà không ai biết.
Câu do AI soạn (`scripts/generate_question_bank.py`) mang `provenance.origin = "ai"` và `review_state`:

Trước khi ghi, generator còn loại (lý do `cue`) ba lỗi mà lint và hai lần trả lời mù không thấy, tìm ra khi duyệt lô đầu
trên prod (2026-12-25): đáp án lặp lại chữ ngay cạnh chỗ trống ("___ the committee reviewed", key "Had the committee");
đáp án mang đại từ trong khi sau chỗ trống đã có danh từ ("managed to ___ her landlord", key "get him to"); và cả ba phương
án nhiễu đều chứa đáp án ("Notwithstanding" giữa "Notwithstanding of/to/from"), nên đoán được mà không cần biết ngữ pháp.
Đây là heuristic theo token: đôi khi loại oan một câu đúng (ví dụ "as ___ the shareholders" với key "did"), và mất một bản nháp
rẻ hơn một câu hỏng lọt vào đề.

| `review_state` | Nghĩa | Được rút vào đề? |
|---|---|---|
| `needs_review` | vừa soạn, đã qua mọi kiểm tra tự động, `is_active=false` | không |
| `approved` | admin duyệt đúng văn bản hiện tại | có, nếu `provenance.review.hash` còn khớp |
| `rejected` | admin từ chối kèm lý do ≥ 20 ký tự, `is_active=false` | không |

Cổng nằm ở `question_review.is_servable` và `_section_pool` gọi nó **mỗi lần** rút câu, nên đổi nội dung thẳng trong DB
(prompt, options, answer, explanation, difficulty_level) làm câu ngừng được rút ngay, không cần ai nhớ tắt `is_active`.
`review_state` và `provenance` chỉ do máy chủ ghi: không có trong `QuestionCreate`/`QuestionUpdate`, chỉ có trong
`QuestionResponse`.

**Đường duyệt** (Content Lab → Question Bank → hàng đợi "AI drafts waiting for review"):
`POST /admin/questions/{id}/review {decision, reason, expected_hash}`. Duyệt phải gửi `expected_hash` = `content_hash` mà
`GET /admin/questions` trả cho người duyệt; văn bản đã đổi kể từ lúc đó → 409 `content_changed`, không duyệt. Duyệt chạy lại `content-lint` (ai-service không trả lời hoặc trả danh sách rỗng → 503
`lint_unavailable`, luật chặn → 422 `lint_blocking`, câu không chấm chắc chắn được → 422 `not_gradable`), lưu `{by, at, hash}`,
rồi mới bật `is_active`. `PUT /admin/questions/{id}` từ chối (422 `needs_review`) bật `is_active` cho câu AI chưa duyệt đúng
văn bản đó; sửa nội dung một câu AI đã duyệt đưa nó về `needs_review`, tắt, `provenance.edited=true`.

**Pipeline sinh câu** (`qbank-gen-v1`, descriptor `descriptors-v1`): bản nháp (40% ngữ pháp trong ngữ cảnh, 40% từ vựng/collocation
trong câu, 20% cloze ≤ 60 từ, MCQ 4 lựa chọn một đáp án) → kiểm shape → trùng stem (stem_key + Jaccard ≥ 0,8 với mọi hàng
trong bank, kể cả `learning_eval` không active, và `PLACEMENT_QUESTIONS`) → `content-lint` (không trả lời ⇒ dừng, không ghi,
exit 2) → hai lượt giải mù `blind-answer-v1` (thứ tự lưu, rồi thứ tự xáo; cả hai phải trùng đáp án) → "những lựa chọn nào một
biên tập viên cẩn thận chấp nhận" (> 1 ⇒ bỏ). Chỉ sau đó mới ghi `is_active=false, review_state="needs_review"`. Mặc định là
dry-run; `--write` mới ghi; `--max-calls` chặn quota Groq. Concept id chỉ lưu khi `kg_concepts` trả đúng id đó; `grammar_id` chỉ
khi tên khớp một `GrammarItem` có thật. Mô hình ghi tiền đề C2 là danh sách cố định (phạm vi, văn phong, sắc thái, rào đón,
liên kết hiếm, đảo ngữ…), diễn giải theo CEFR Companion Volume (2020), không trích nguyên văn.

**Đáp án chỉ hiện tới phần trượt đầu tiên.** `GET /proficiency/level-exam/{id}/result` chỉ trả `correct_answer`, `is_correct`,
`explanation` cho các phần từ đầu đến phần đầu tiên không đạt (đạt hết thì hiện hết); phần cao hơn có `hidden: true`, không khoá,
không giải thích, và trong `sections` chỉ còn `{level, hidden: true}` (không `correct`/`total`/`passed`). `score` trong submit và
`/result` là điểm trên các phần được hiện (`visible_percent`). Lý do: bài thi lần sau có thể rút đúng các câu ở phần cao hơn, và một người B1 học thuộc đáp án C1/C2 là
chứng nhận không đo gì. Phiên hết hạn chưa chấm chỉ hiện phần đầu.

**Xuất/nhập** (`reference_content`): hai cột mới nằm trong `QUESTION_COLUMNS`; file xuất cũ không có chúng thì import không ghi đè
chúng (một file cũ không được biến câu AI thành câu "người viết" mà đề rút được).
