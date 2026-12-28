# Đưa khoá và bài học mới vào hệ thống

Ba đường đi vào, một cổng ra. Mọi bài đều vào ở trạng thái `needs_review`; người duyệt là
lớp bắt buộc (cùng model giải mù hay bỏ sót), chuẩn nội dung ở
[COURSE_CONTENT_STANDARDS.md](../COURSE_CONTENT_STANDARDS.md).

| Nguồn | Dùng khi | Cách chạy | Kết quả |
|---|---|---|---|
| Danh sách từ có nhãn CEFR | Khoá từ vựng theo chủ đề | Admin → Content Lab: tải CSV/JSON có cột `declared_cefr` (`word`, `part_of_speech`, `topic`, `definition`…), chọn nguồn tham chiếu `oewn`, `cmudict` | Khoá nháp, bài do LLM Groq viết theo mission, đã qua giải mù và `item_rules` |
| Văn bản mở đã ghim | Bài đọc A1–B2 | `scripts/generate_reading_lessons.py --level A2` (in ra); thêm `--write` để lưu | Khoá nháp "Reading from open sources - A2", mỗi bài ghi nguồn + giấy phép trong mô tả |
| Bộ bài tập mở / tệp bài tập | Nhập sẵn câu hỏi | Admin → Khóa học → Nhập dữ liệu ([OPEN_COURSE_IMPORT.md](../OPEN_COURSE_IMPORT.md)) | Khoá nháp, giữ nguồn và giấy phép |

## Bài đọc từ nguồn mở

- Nguồn chỉ là mục trong `backend-service/scripts/reading_passage_manifest.json`: Simple English
  Wikipedia theo `oldid` (CC BY-SA 4.0). Thêm mục mới = kiểm giấy phép và robots.txt, ghim `revision`.
  Không có đường dán URL tự do.
- Mỗi câu phải trích một câu thật trong đoạn; lượt giải mù phải trả lời giống và trích đúng. Dưới 4 câu
  sống sót thì bài bị từ chối. Lời giải hiển thị chính là câu trích đó.
- Prompt chưa được thử với model thật khi viết (không có khoá Groq ở máy dev): lần đầu chạy không có
  `--write`, đọc kết quả, rồi mới ghi. Dùng `--concurrency 2 --delay 6` (mức đã đo trên free tier).

## Duyệt và xuất bản

1. Panel Duyệt & xuất bản của khoá (`CoursePublishDialog`): bấm **Duyệt các bài sạch** để duyệt các bài
   không có cờ cảnh báo. Bài có cờ hoặc sai dạng bị giữ lại, mở từng bài để xác nhận từng câu cờ.
2. Cổng xuất bản kiểm `playable`, `review`, `ai_evidence`, `source_licence`, `level_fit`, `item_quality`.
   Chỉ `level_fit`, `ai_evidence_legacy` và `item_quality` được miễn với lý do từ 20 ký tự.

## Khoá cũ chưa có nhãn

`scripts/backfill_course_labels.py` (mặc định chỉ báo cáo): `Lesson.skill` từ kỹ năng bài tập đo được,
`vocab:<từ>` cho câu hỏi về một từ có trong `vocabulary_items`, và với `--outcomes` một câu "You can …"
do model đề xuất. Không ghi đè, bỏ qua bài đã `approved`, giữ nguyên `review_status`, sao lưu bài vào
`--backup-dir` trước `--write --i-understand`. Chạy từng khoá (`--course`), đọc `--report` CSV trước.
Trên prod: `docker exec lexilingo-backend-service python -m scripts.backfill_course_labels --report /tmp/labels.csv`.
Sau khi ghi, `audit_course_content.py --concept-coverage` để so lại, và `export_course_content.py` để
cập nhật JSON trong repo.

## Chưa có

Danh sách từ có nhãn tự động (bảng `vocabulary_items` toàn `cefr_source=unverified`, nguồn gốc và giấy phép
chưa xác nhận nên không dùng làm nguồn); nhập URL tự do; bài Listening từ nguồn; CEFR-J Grammar Profile
để kiểm cấp ngữ pháp; chạy hàng loạt nhiều job content agent.

## Course content invariant and item shapes (from CLAUDE.md)

_Moved verbatim from `CLAUDE.md` on 2026-12-24: CLAUDE.md keeps the rule, this keeps the reason. Bracketed numbers are line ranges of `CLAUDE.md` at commit `c7bb6abf`._

[517-559]

### Course Content Invariant

A lesson is playable only if `content.exercises` is non-empty. Consequences:

- Use `Lesson.exercise_count` (or `count_exercises()`), never `total_exercises`, to decide "is this learnable?" — the column is auto-synced by a `@validates("content")` hook, so don't set it by hand.
- Learner-facing endpoints (roadmap, course detail) hide lessons without exercises; `/learning/lessons/{id}/start|content` reject them with 409 in production.
- Publishing a course goes through one gate, `content_evidence.course_readiness` (`CourseCRUD.publish_blockers` delegates to it); it fires on the draft→published transition only and every publish writes a `CoursePublishRecord`. Checks: playable, per-lesson review, AI evidence, can-do outcome, source licence, level fit, item quality. Only `level_fit`, `ai_evidence_legacy` and `item_quality` can be waived, with a stored reason of 20+ characters. Level fit is measured by ai-service (`/internal/cefr-profile`, `AI_ADMIN_API_KEY`) because the CEFR-J list is commercially licensed and stays there: only per-level counts cross the boundary, and an unreachable service gives verdict `unknown` ("level service unavailable"), never a failed publish request.
- **AI content must carry evidence the server wrote.** `Lesson.content["provenance"]` (origin, model, prompt version, per-exercise `verified|unverifiable|dropped|edited`) is stripped from client content and rebuilt in `content_evidence`; an exercise is `verified` only if its producer says so. Each lesson has a review state (`needs_review|approved|legacy`) bound to a hash of its whole learner-visible content, so any edit withdraws approval. Why: model-written lessons used to go live on a single click. AI exercises are never saved into a published course, and importer/seed/crawl publish only through the gate (`--restore-published --reason` is the one disaster-recovery bypass, for courses missing from the DB).
- All admin lesson edits must go through `_apply_lesson_update` in `routes/admin_courses.py` — both `PUT /lessons/{id}` and `PUT /lessons/{id}/content` share it.
  `/content` keeps stored content keys the client did not send (`source` carries the licence); `PUT /lessons/{id}` replaces them.
  Editors send back `content_hash` as `expected_content_hash`; if the content changed since, the save is a 409 `lesson_changed`.
- `scripts/audit_course_content.py` reports/repairs existing data (`--fix-counters`, `--fix-matching`, `--fix-unplayable`, `--evidence`).

What content must satisfy, where each rule lives, which standards and sources it rests on, and the pre-publish
checklist: `docs/COURSE_CONTENT_STANDARDS.md`. `publish_blockers` now runs the shape check too, so it is the one
gate every writer passes; LLM-generated choice items go through a blind second pass (`blind-answer-v1`;
the content agent uses `-v2`, which also checks matching and arrange items).
**The prompt is a request, `content_agent/item_rules.py` is the law** (`item-rules-v3`). Backend asks it
through `/internal/content-lint` (counts only, no words) for admin AI drafts, the batch script and the
`item_quality` gate. Generator warnings live in `provenance.verification.flags`; approval refuses until
each is acknowledged, and editing an exercise drops its flag. The same-model judge misses "two
acceptable answers", so human review is not optional.

Admin lesson writes are shape-checked by `exercise_shape_problems`
(`app/models/course.py`) and refused with a 422 naming the exercise; the
`@validates("content")` hook also derives `type` from `ui_type` for every
writer, because the grader picks its rule from `type`. Other writers (content
agent, scripts) are not shape-checked; `audit_course_content.py` reports the
same rules. The shapes that have already been broken once:

- **Pair types** (`match_word_to_meaning`, `categorization`, `cognitive_fluidity`):
  `options` is every key followed by every value, `correct_answer` is
  `"key1:value1, key2:value2"`. **The separator is `", "`** — the grader
  (`_normalize_answer` in `services/answer_matching.py`) and `fix_matching_options` both
  split on `,`, so a `|` join grades every answer wrong and corrupts the repair.
- **`arrange_the_sentence`**: `options` is the shuffled word bank, `correct_answer`
  the full sentence — the answer is never one of the options. Use
  `arrange_bank_matches()` / `arrange_tiles()` in `app/models/course.py`, never the
  generic "answer must be in options" check.
- **`image_based_choice` has no asset pipeline.** Generators must not emit it; the
  app renders a grey placeholder and the question becomes unanswerable.
- Both matching widgets shuffle the right column with a seed from `exercise.id`;
  content stores the pairs aligned, so an unshuffled column gives the answer away.


## Seed run order (from CLAUDE.md)

_Moved verbatim from `CLAUDE.md` on 2026-12-24: CLAUDE.md keeps the rule, this keeps the reason. Bracketed numbers are line ranges of `CLAUDE.md` at commit `c7bb6abf`._

[571-595]

### Seed Run Order

```
seed_courses_directly.py → seed_analytics.py → seed_demo_data.py → seed_questions.py
```

`seed_data.py` and `seed_courses.py` no longer exist in the repo (removed from git tracking in `0fcd9547`, 2026-03-12) — `seed_courses_directly.py` is their replacement.

Expected DB state after full seed: 109 users, 1614 daily activities, 98 questions.

`seed_courses_directly.py` only seeds the 2 small sample courses in
`app/core/sample_data_catalog.py`. The 15 large courses (IELTS, Business,
Advanced…) live in `backend-service/content/courses/*.json` (`export_course_content.py` /
`import_course_content.py`), and the database is the source of truth for edits made since.
New content comes from the content-agent (`/admin/content-agent`, word lists), from
`scripts/generate_reading_lessons.py` (pinned open passages) and from the open-course
importers; all land as drafts. The whole route, in `docs/runbooks/course-content-pipeline.md`.

After any course seed, verify playability before trusting the app:

```
venv/bin/python3 scripts/audit_course_content.py               # report
venv/bin/python3 scripts/generate_exercises_ai.py              # fill empty lessons
venv/bin/python3 scripts/audit_course_content.py --fix-counters
```


## Content ETL, Groq and reference corpora (from CLAUDE.md)

_Moved verbatim from `CLAUDE.md` on 2026-12-24: CLAUDE.md keeps the rule, this keeps the reason. Bracketed numbers are line ranges of `CLAUDE.md` at commit `c7bb6abf`._

[597-712]

### Content ETL / Crawl — what actually feeds courses

- `ai-service/api/services/content_etl/` — license-gated **lexical corpus** ETL
  (OEWN, CMUdict, CEFR-J, Tatoeba, Wikidata, LibriSpeech, Common Voice). It
  produces vocabulary/pronunciation records — **never lessons**.
  Run it with `python -m api.services.content_etl.cli sync --sources cmudict,oewn
  --write` (add `--storage-root` outside the container; the default
  `/data/content-etl` only exists there).
  - A dataset is **on only when its ref/version *and* its sha256 are pinned** in
    the env; unpinned datasets are skipped rather than blocking startup. CEFR-J
    stays unpinned on purpose — its licence is commercial.
  - Pinned 2026-08-17: `CONTENT_ETL_CMU_REF=74790861…` (cmudict.dict, 126,052
    records), `CONTENT_ETL_OEWN_VERSION=2025` (185,129 records).
  - **Its fixtures were more forgiving than the real downloads**, so all three of
    these shipped broken and each returned "0 approved records": cmudict.dict is
    lowercase with `#` notes (the fixture was uppercase), the OEWN release is
    gzipped and namespace-free (the fixture was plain namespaced XML), and OEWN
    multi-word lemmas need their `source_url` percent-encoded or the URL
    validator rewrites the value and the record checksum no longer matches.
    Test adapters against a fixture shaped like the real artifact.
- `backend-service/app/services/content_agent_apply.py` — the only path that
  builds course → unit → lesson **with exercises**. Lands courses unpublished.
- **Which LLM actually generates.** The content agent picks `GroqMissionGenerator`
  when Groq keys exist, else Gemini, else deterministic templates. Both LLM paths
  fall back to those templates per lesson on *any* error, so a dead key looks
  like "generation worked" while producing "Listen, then repeat the target
  phrase clearly." — check the wording before trusting a job.
  List what is actually available with
  `curl https://api.groq.com/openai/v1/models -H "Authorization: Bearer $KEY"`.
- **Groq is `qwen/qwen3.8-27b` everywhere, and every request must carry
  `reasoning_effort: "none"`** (2026-08-19). Without it qwen writes `<think>`
  prose into `content`, so every JSON parser here fails; with it the stream is
  clean (`finish_reason=stop`) and a `max_tokens: 80` translate call answers in
  full. `_qwen_reasoning_overrides` in `trace_cag/llm_client.py` is the one
  place that decides this — `_throttled_post_json` injects it for every Groq
  caller that routes through it, and the four that post with a raw httpx client
  (`ranking_agent_insights`, `notification_agent/nodes`, `ollama_qwen_handler`,
  the streaming path in `generate.py`) spread it into their payload by hand.
  Add a fifth caller and you must do the same.
  `ai-service/tests/test_architecture_guards.py` fails when a module that names a Groq
  endpoint does neither; it also freezes the routes that touch Mongo directly (new ones fail).
- **Never set `GROQ_MODEL` to a compound model.** `groq/compound-mini` is
  agentic: when streaming it emits the whole reply as `delta.reasoning` and
  never as `delta.content`, and it answers out of `openai/gpt-oss-120b`'s
  200k tokens/day org budget. On 2026-08-19 that budget ran out and 6 of 7
  keys returned a **mid-stream SSE error frame after a 200 header** — Lexi
  showed "Squawk! I'm temporarily unavailable" with not one line in the logs.
  The stream loop now logs that frame; `GEMINI_API_KEY` is still unset in
  prod, so Groq failing means there is no second provider.
- Groq decommissions models without notice: `llama-3.1-8b-instant`,
  `llama-3.3-70b-versatile` and `openai/gpt-oss-120b` are all gone or
  quota-bound. Generation (`CONTENT_AGENT_GROQ_MODEL`, `EXERCISE_GEN_MODEL`)
  is on qwen too, but keeps reasoning **on**: its budget is uncapped and
  `response_format: json_object` pins the output, so thinking costs quality
  nothing there.
- `backend-service/scripts/generate_exercises_ai.py --regenerate` rewrites
  lessons that are already playable but weak (fewer than 3 distinct ui_types, no
  production task, or a generic "Match the words with their meanings" prompt). It
  only overwrites once the replacement passes `sanitize_exercises`, so a failed
  call leaves the old content in place. Groq's free tier rate-limits hard:
  `--concurrency=2 --delay=6` completed 93/93, `--concurrency=4 --delay=1` lost
  93 of 249 to 429s.
- **Seeds choose the words; references only fill gaps.** `plan_curriculum` selects
  words strictly by `declared_cefr`, and OEWN/CMUdict carry no CEFR label, so a
  job needs a labelled source (`admin_upload`, or `cefr_j` — commercial licence;
  `existing_cefr` is an alias for it) and the backend refuses one without
  (`require_labelled_source`). Role lives in `SourcePolicy.role`. A `reference`
  snapshot is **never loaded into the job** (so it does not count against
  `CONTENT_AGENT_MAX_RECORDS`, and OEWN's 185,129 records are fine): after the
  planner has picked its words, `enrichment.enrich_plan` streams the snapshot
  (`SnapshotStorage.find_records`) for exactly those words and fills only fields
  the seed lacks — an admin's own definition is never replaced, and an example is
  taken only with the definition it was written for. Each borrowed field is
  recorded in `lineage.enrichment` (snapshot id, record id, licence, attribution);
  the item's own `attribution_text` stays the seed's because the backend gate
  compares it with the pin, so OEWN's CC-BY credit travels in the manifest and
  the lineage. The gate rejects an enrichment entry pointing at an unpinned
  snapshot. Every pinned snapshot must appear in `source_manifest`, used or not.
- **What real OEWN/CMUdict taught** (fixtures had hidden all of it): OEWN keeps
  example sentences on the `Synset` (`<Example>`), there is no `SenseExample`;
  senses are listed most-common-first within an entry, but the pipeline sorts by
  hash, so adapter v2 records that order as `metadata.sense_rank` — picking the
  "shortest definition" gave dog = "informal term for a man". Without a rank the
  enricher refuses to guess. CMUdict needs its stress digit (`AH0` ə vs `AH1` ʌ),
  so v2 keeps it; `phonetics.arpabet_to_ipa` converts to the IPA that
  `VocabularyItem.pronunciation` stores. OEWN's own `<Pronunciation>` is not used:
  24% coverage, mixed US/GB, missing for water/book/school.
- **A new adapter version gets its own snapshot key.** `(source, version)` is
  immutable, so adapter v≥2 output lands under `"<version>+a<N>"`
  (`sources._snapshot_version`); v1 snapshots keep their name and stay as the
  rollback. After deploying, run `sync` once: `active` moves to `…+a2`. A job
  already pinned to a v1 snapshot is unaffected, but v1 OEWN has no `sense_rank`,
  so it enriches nothing (the preview says "oewn matched none…").
- **CEFR-J adapter was checked against the real file** (public 1.5 CSV, 7,799
  rows; the old fixture had no `pos`). One headword is listed once per part of
  speech (`about` = adverb + preposition) and 167 rows hold spelling variants
  (`color/colour`), so the record id includes `pos` — hashing the word alone
  quarantined 12% as duplicates and the 2% ceiling failed the whole sync — and the
  first (American) spelling is kept. Grammar classes with no enum slot map to the
  nearest WordNet class (`number`→noun, `determiner`→adjective); the modal
  auxiliaries, infinitive `to` and contractions (`'m`) are dropped because no
  dictionary sense is right for them (WordNet's `can` is "preserve in a can").
  Result: 7,780 approved, 2 quarantined. The planner teaches a word once per unit
  even when two parts of speech survive, because the lesson cursor advances a fixed
  number of entries and a skipped duplicate made consecutive lessons overlap.
- **IELTS papers are generated, never copied.** `generate_ielts_paper.py` fetches only the
  manifest's pinned passages (Wikipedia by `oldid` through the robots-allowed
  `/wiki/<title>?oldid=` form, because `/api/` and `/w/` are `Disallow`ed there; Gutenberg
  by ebook id; `.gov` pages), writes questions with qwen (reasoning on), then a blind second
  pass must answer each one identically and quote evidence that really occurs in the passage.
  Below 40 survivors the paper is refused. It lands `is_published=false` with `provenance`
  for the PR #732 gate. Reading only; Listening is not generated.
- `flutter-app/data/crawler/` (BBC) — **deleted 2026-08-20**. It was unreferenced
  anywhere, wrote to a `flutter-app/courses/` directory that does not exist, and
  its export format carried no lessons or exercises. Recover from git history if
  it is ever wanted; do not resurrect it as a course source.
