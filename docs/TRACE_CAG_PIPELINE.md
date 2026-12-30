# TRACE-CAG Pipeline — từ input đến output

> Tài liệu đọc mã nguồn tại snapshot ngày 2026-11-10. Mục tiêu của tài liệu là mô tả implementation đang chạy, không chỉ mô tả kiến trúc trong README. Các tham chiếu `[S…]` trỏ tới mã nguồn ở cuối tài liệu.

## 1. Tóm tắt điều hành

TRACE-CAG của LexiLingo là một pipeline gia sư tiếng Anh có trạng thái, được điều phối bằng LangGraph `StateGraph`. Pipeline kết hợp:

- cache câu trả lời có chứng chỉ trạng thái (`reuse | patch | full`);
- Knowledge Graph KuzuDB;
- chẩn đoán ngữ pháp và ý định bằng LLM, có rule fallback;
- JIT mini-graph trích xuất entity từ chính câu hỏi;
- truy hồi lai: lexical/TF-IDF, graph traversal, dense embedding, graph analytics, learner-state overlay và tài liệu ngoài;
- sinh câu trả lời được grounding bằng context đã truy hồi;
- đánh giá, cache-write, lưu hội thoại và phát observation cho learner state.

Luồng production chính:

```mermaid
flowchart TD
    A[HTTP text / voice] --> B[STT nếu input voice]
    B --> C[AIOrchestrator.process]
    A --> C
    C --> D[input_node]
    D --> E[cache_gate_node]
    E -->|reuse hoặc patch| Z[END / format response]
    E -->|full| F[kg_diagnose_node]
    F --> F1[KG expand]
    F --> F2[Diagnosis]
    F --> F3[JIT mini-graph]
    F1 --> G[Merge + learner overlay]
    F2 --> G
    F3 --> G
    G -->|confidence < 0.5| H[ask_clarify_node → END]
    G -->|A1/A2 có lỗi hoặc yêu cầu tiếng mẹ đẻ| I[vietnamese_node]
    G -->|bình thường| J[retrieve_node]
    I --> J
    J --> K[generate_node]
    K --> L[cache write + action plan]
    L --> Z
    Z --> M[format scores/metadata]
    M --> N[persist Mongo/Redis + learner observations]
    N --> O[JSON hoặc SSE + TTS ngoài TRACE-CAG]
```

Điểm quan trọng:

1. Cache hit kết thúc graph trước diagnosis/retrieval/generation.
2. Cache miss chạy KG expansion, diagnosis và JIT graph song song.
3. Production không có vector database chuyên dụng. Embedding concept được giữ trong RAM và cosine similarity được tính bằng NumPy.
4. KuzuDB là graph database và là nguồn topology tri thức chính.
5. TTS node có trong source nhưng không nằm trong graph production; caller Lexi Chat thực hiện TTS sau khi có text.
6. Benchmark QA đi qua cùng graph nhưng thay diagnosis/retrieval/generation bằng các nhánh riêng cho corpus, multi-hop và IRCoT.

## 2. Phạm vi và các entry point

### 2.1 Entry point sản phẩm: Lexi Chat

`POST /api/v1/lexi-chat/chat` và `/stream` nhận `LexiChatRequest`. Trước TRACE-CAG, lớp Lexi Chat thực hiện:

1. xác thực user/session và quota;
2. nếu `input_type == "voice"`, decode audio và gọi STT;
3. tải learner card, session recap và durable memory song song;
4. gọi `AIOrchestrator.process(...)` hoặc `pipeline.analyze_for_streaming(...)`;
5. sau pipeline: sanitize output, TTS, persist MongoDB/Redis và observation.

Luồng non-streaming ở `run_lexi_pipeline()` [S17]. Luồng SSE ở `stream_lexi_chat()` [S18].

### 2.2 Entry point tích hợp TRACE-CAG trực tiếp

Route `integration_trace_cag.py` nhận learner snapshot, exercise context và request id, sau đó đi qua portable `TraceCAGService`. Request-id cache ở đây là idempotency cache Redis TTL 600 giây; nó khác response cache L0/L1 của pipeline [S19].

### 2.3 Orchestrator và lifecycle

`AIOrchestrator` là facade production. Thứ tự khởi tạo:

1. KuzuDB và schema/seed;
2. ModelGateway;
3. compile LangGraph;
4. background warm-up `RetrievalServiceV3`.

Retrieval warm-up chạy nền vì graph analytics + khoảng 15K concept embeddings có thể mất nhiều phút. Request đến sớm sẽ chờ singleton lock thay vì tạo lần hai [S16].

### 2.4 API cốt lõi của pipeline

```python
await TraceCAGPipeline.analyze(
    user_input,
    session_id,
    user_id=None,
    input_type="text",
    learner_profile=None,
    conversation_history=None,
    stt_final=None,
    cache_policy="on",
    retrieval_policy="full",
    diagnosis_policy="auto",
    generation_policy="auto",
    topic_system_prompt=None,
    benchmark_task=None,
    benchmark_context=None,
    benchmark_metadata=None,
    kg_seed_concepts=None,
    return_raw_state=False,
)
```

`analyze()` tạo state, inject history/seeds nếu caller đã tải sẵn, gọi `compiled.ainvoke()`, rồi format state thành response API [S1].

## 3. State truyền xuyên pipeline

`TraceCAGState` là `TypedDict(total=False)`. Các nhóm dữ liệu chính [S2]:

| Nhóm | Field tiêu biểu | Được tạo/cập nhật ở đâu |
|---|---|---|
| Input | `user_input`, `session_id`, `user_id`, `input_type` | caller / `create_initial_state` |
| Policies | `cache_policy`, `retrieval_policy`, `diagnosis_policy`, `generation_policy` | caller |
| Learner | `learner_profile`, `conversation_history`, `learner_concept_states`, `learner_state_epoch` | input node + learner-state client |
| KG | `kg_seed_concepts`, `kg_expanded_nodes`, `kg_paths` | KG expansion |
| Diagnosis | `diagnosis_intent`, `diagnosis_errors`, `diagnosis_root_causes`, scores | diagnosis |
| Retrieval | `vector_hits`, `retrieved_context`, `retrieval_trace`, `retrieval_meta` | retrieve node |
| JIT graph | `jit_soft_graph`, `jit_graph_meta` | JIT extractor |
| Generation | `tutor_response`, `native_hint`, `strategy`, `next_action`, `action_plan` | native/generate/clarify nodes |
| Cache | `cache_decision`, `cache_layer`, `reuse_risk`, `cache_gate_meta` | cache gate |
| Metrics | token usage, latency, `models_used`, `graph_update`, `path` | các node và formatter |

State ban đầu đặt default level B1, confidence 1.0, cache decision `full`, path `slow`, các collection rỗng [S2].

## 4. StateGraph và điều kiện định tuyến

Graph production được compile như sau [S1][S3]:

```text
input_node
  → cache_gate_node
      ├─ decision ∈ {reuse, patch} → END
      └─ full → kg_diagnose_node
                   ├─ confidence < 0.5 → ask_clarify_node → END
                   ├─ native request → vietnamese_node → retrieve_node
                   ├─ A1/A2 và có error → vietnamese_node → retrieve_node
                   └─ còn lại → retrieve_node
                                      → generate_node
                                      → END
```

Lưu ý:

- `kg_expand_node` và `diagnose_node` vẫn được đăng ký riêng nhưng graph chính gọi wrapper `kg_diagnose_node` để chạy đồng thời.
- Graph không có node TTS: Lexi Chat caller tổng hợp giọng nói sau khi có text.
- `ask_clarify_node` tạo câu trả lời hoàn chỉnh và kết thúc, không retrieval/generation tiếp.

## 5. Bước 0 — tiền xử lý ngoài TRACE-CAG

### 5.1 Text input

`request.message` trở thành `user_input`.

### 5.2 Voice input

Lexi Chat chạy STT trước khi gọi TRACE-CAG. Transcript thành `user_input`; TRACE-CAG chỉ thấy text và metadata `input_type/stt_final`. Vì vậy INPUT luôn đi thẳng tới cache gate [S3][S17].

### 5.3 Learner context ngoài pipeline

Lexi Chat tải song song:

- learner card/profile;
- các fact phù hợp với câu hỏi;
- session recap nếu là hội thoại mới;
- durable memory.

Các dữ liệu này được merge vào `learner_profile`. Nếu câu trả lời chứa live personal facts/memory, caller tắt cache để tránh trả XP/streak/level cũ [S17].

## 6. Bước 1 — `input_node`

### 6.1 Mục tiêu

`input_node` nạp context còn thiếu và ghi dependency đầu tiên [S4]:

- Redis learner profile;
- Redis conversation history nếu caller chưa truyền;
- learner-state epoch từ backend service;
- phát hiện yêu cầu giải thích bằng tiếng mẹ đẻ;
- dependency token cho learner profile.

### 6.2 Thuật toán và concurrency

- Profile và history Redis chạy bằng `asyncio.gather`.
- Learner-state epoch chạy thành task song song với Redis.
- Redis budget mặc định `TRACECAG_INPUT_REDIS_BUDGET_MS=500`.
- Redis hỏng/timeout: pipeline tiếp tục với profile request/default và history rỗng.
- Learner-state epoch hỏng: đánh dấu degraded; personalized cache sẽ bị bypass để không reuse state cũ.

### 6.3 Merge rule

```python
learner_profile = {**cached_profile, **request_profile}
```

Profile từ request thắng Redis nếu trùng key. Nếu caller truyền history, node không đọc Redis history lần nữa.

### 6.4 Dependency tracking

Node tạo dependency:

```text
key        = learner:<user-or-anonymous>:profile
kind       = learner
version    = learner state epoch hoặc SHA-256 stable token của profile
provenance = learner-state hoặc request-profile
```

Dependency này được đưa vào cache certificate và reverse invalidation sau này [S4][S20].

## 7. Bước 2 — cache gate RAPID/SCAR-L1

### 7.1 Ý nghĩa các tầng

| Tầng | Lookup | Mục tiêu |
|---|---|---|
| L0 | exact response-cache key | cùng user scope + normalized query + level (+ benchmark mode) |
| L1 | graph/state bucket aliases | câu gần giống nhưng state/concept/relation tương thích |
| Full | không reuse | chạy toàn bộ reconstruction |

Redis là shared authority trong production; in-process LRU chủ yếu là fallback benchmark/Redis-disabled [S5].

### 7.2 Điều kiện bypass cache

Cache trả `full` ngay nếu:

- `cache_policy != "on"`;
- user có learner-state nhưng epoch unavailable;
- không tạo được HMAC user scope do thiếu secret;
- request anonymous/không có user scope.

Điều này có nghĩa response cache production là personalized, không dùng global anonymous cache [S5].

### 7.3 Cache key và privacy scope

```text
user_scope = HMAC-SHA256(secret, user_id)[:24]
L0 key     = MD5(user_scope || normalized_input || CEFR_level || benchmark_mode?)
```

Raw user id không nằm trong key. L1 bucket còn chứa intent, profile epoch, conversation-turn bucket và concept/entity/relation hints [S5].

### 7.4 Cache certificate

Mỗi cached artifact lưu `CacheAdmissibilityCertificate` schema v5 (`CERTIFICATE_SCHEMA_VERSION`), gồm:

- normalized query, intent, CEFR, native language;
- HMAC user scope và profile epoch;
- policy version, KG schema/content dependencies;
- concepts, answer target, relation path;
- evidence/source/freshness hashes khi có;
- dependency trace;
- patchable slots;
- factual projection hash và provenance projection hash.

Hard gates kiểm tra user scope, schema, required dimensions, level, language, profile epoch, intent, target, versions, relation path, concept overlap và TTL [S6].

### 7.5 SCAR risk score

Sau hard gates, L1 tính:

```text
ρ = 0.20 × intent_drift
  + 0.30 × (1 − concept_jaccard)
  + 0.15 × (1 − relation_jaccard)
  + 0.20 × evidence_drift
  + 0.15 × max(age_ratio, version_drift)
```

Mặc định:

```text
τ_reuse = 0.25
τ_patch = 0.55
concept_floor = 0.50
```

Decision:

- normalized query giống và `ρ <= τ_reuse` → `reuse`;
- state-compatible near hit và `ρ <= τ_patch` → `patch`;
- còn lại → `full`.

Adaptive controller có thể thay các threshold trong benchmark/adaptive mode [S6][S24].

### 7.6 Patch thực sự làm gì?

Patch chỉ được phép trên slot được certificate khai báo. Implementation hiện có hai biến đổi nhẹ:

- thay marker CEFR `(B1)` → `(B2)` nếu level đổi;
- append `(Also related: ...)` cho concept mới, nhưng lọc token lexical nội bộ.

Sau patch, factual projection và retrieval provenance bắt buộc giữ nguyên hash. Production certificate thường không khai báo patchable slot nếu caller không cung cấp hints, nên `patch` thực tế bị giới hạn mạnh [S5].

### 7.7 Cache hit output

Cache hit phục hồi:

- `tutor_response`;
- retrieval trace;
- strategy;
- diagnosis errors và scores;
- action plan.

Nó đặt `path="fast"`, `ttft_ms=1`, `models_used=rapid_reuse_*` hoặc `rapid_patch_*`, sau đó graph đi thẳng tới END [S5].

### 7.8 Invalidation

Cache entry ghi dependency reverse edges. Khi KG/profile/policy mutation phát version mới, hệ thống tìm đúng artifact phụ thuộc và evict thay vì clear toàn bộ cache [S20]. Trước khi serve, dependency snapshot được recheck để chặn mutation xảy ra giữa lúc lookup và trả response.

Dependency token chỉ nằm trong RAM của process (`_MEM_DEPENDENCY_TOKENS`). Sau mỗi lần restart/deploy, entry Redis còn sống bị từ chối với `dependency_token_unavailable:<key>` (fail-closed) cho tới khi slow path chạy lại đúng scope đó. Số hit bị mất vì vậy đếm ở `tracecag_cache_token_unavailable_{l0|l1|l1_shadow}_{kind}_total` (`GET /api/v1/ai/monitoring/dashboard`, `telemetry.counters`, cần admin key). Counter cũng ở trong RAM: về 0 mỗi lần deploy, nên đọc trước deploy kế tiếp; mẫu số (số hit) lấy từ turn metrics. Chỉ làm snapshot token khi con số này đáng kể.

## 8. Bước 3 — `kg_diagnose_node`: ba nhánh song song

Khi cache miss, wrapper chạy:

```python
await asyncio.gather(
    kg_expand_node(state),
    diagnose_node(state),
    _jit_graph_extract_node(state),
)
```

Sau merge, nó batch-load learner state cho tối đa 60 concept được chọn [S4]. Latency lý tưởng là `max(KG, diagnosis, JIT)` thay vì tổng ba nhánh.

## 9. Nhánh 3A — Knowledge Graph expansion

### 9.1 Nguồn graph

KuzuDB schema chính [S9]:

```text
Concept(id, title, keywords, level)
User(id)
Edge(Concept → Concept, relation)
Mastery(User → Concept, score)   # không còn ai ghi/đọc trong runtime, xem mục 12
```

Nguồn seed/sync:

- `ai-service/data/kg/seed_graph.json`;
- `ai-service/data/knowledge_extended.json` nếu có;
- các file runtime trong `ai-service/data/kg/*.json` được allowlist.

Production cấm namespace `concept:benchmark.*` trộn vào runtime KG.

### 9.2 Seed concept matching

`collect_seed_concepts()` ghép ba nguồn theo thứ tự [S4]:

1. semantic TF-IDF seeds, top 5;
2. exact/keyword IDF seeds;
3. regex grammar/topic patterns.

Deduplicate nhưng giữ thứ tự. Khi concept cache trong bộ nhớ đã warm, việc này là CPU thuần (~30 ms) nên chạy trên thread để lời gọi Groq của diagnose bắt đầu ngay; nếu cache chưa build được lúc khởi động thì nó phải query Kuzu (connection không thread-safe) nên chạy trên event loop.

#### Semantic TF-IDF seed

Khi warm-up, service tạo TF-IDF vector sparse từ `title + keywords`. Query chỉ duyệt posting list của token xuất hiện, thay vì scan toàn bộ concept. Cosine sparse > `0.05`, lấy top-k [S9].

#### Keyword/IDF seed

Inverted index tính:

```text
idf(token) = log((N + 1) / (df + 1)) + 1
score       = matched_idf / total_query_idf × CEFR_boost
```

`CEFR_boost`:

- cùng level: `1.0`;
- lệch một level: `0.8`;
- xa hơn: `0.6`.

Nếu toàn bộ title token nằm trong query, score được nhân title-match boost [S9].

#### Regex seed

Các pattern bắt lỗi phổ biến như subject–verb agreement, tense, article, preposition, word order, modal, conditional; đồng thời nhận diện topic như social media, transport, emotion, job interview [S4].

### 9.3 Best-first graph traversal

Nếu KG expansion bật, pipeline gọi:

```text
max_hops  = 2
max_nodes = 10
```

Priority queue dùng PedWeight theo khoảng cách CEFR [S10]:

```text
same level  → 1.0
±1 level    → 0.7
khác        → 0.3
```

Low-value relation bị giảm trọng số. Nếu mastery traversal bật:

```text
weight *= 1 + β × (1 − 2 × mastery)
```

Concept yếu được ưu tiên, concept đã master bị giảm. Mỗi node query tối đa 50 outgoing edges; traversal dừng ở hop/node budget.

Shared, non-personalized traversal được cache Redis 30 phút bằng SHA-1 của seeds + level + budgets. Personalized mastery traversal không dùng shared cache [S10].

### 9.4 Output KG branch

```text
kg_seed_concepts
kg_expanded_nodes[{id, relation, title, keywords}]
kg_paths[{from_id, to_id, hops}]
graph_update
dependency kg:tracecag:main = KG content version
```

Nếu KG disabled hoặc lỗi, branch degrade thành list rỗng; không làm hỏng toàn turn.

## 10. Nhánh 3B — diagnosis

### 10.1 Nhiệm vụ

Diagnosis trả:

- tối đa 2 lỗi quan trọng;
- intent `correct | explain | practice | ask`;
- fluency, grammar, confidence;
- learner facts được user tự khai;
- root-cause concept IDs;
- vocabulary CEFR estimate.

### 10.2 Benchmark bypass

Với `benchmark_task ∈ {multihop_qa, retrieval_qa}`, diagnosis được bypass: intent `ask`, không error, confidence/grammar/fluency = 1.0 [S4].

### 10.3 Rule-forced mode

Nếu `diagnosis_policy="rules"`, dùng regex rules; không gọi LLM. Đây cũng là degraded retry mode của Lexi Chat [S4][S17].

### 10.4 LLM diagnosis chain

Thứ tự:

1. local Qwen qua ModelGateway;
2. Groq model diagnose, temperature 0, max 400 tokens;
3. rule-based fallback.

Prompt yêu cầu JSON. Parser:

- regex lấy object JSON trong output;
- chỉ giữ error span thực sự xuất hiện trong câu user;
- tối đa 2 errors;
- sanitize self-stated facts;
- map label về concept root cause.

`KG_DIAGNOSIS_BRIDGE`:

- `off`: legacy free-text label mapping;
- `map`: normalize/mapping vào 24 closed labels;
- `closed`: prompt bắt buộc đúng label set và đếm invalid label.

### 10.5 Vocabulary estimate

`EvaluationAgent` kiểm tra marker words từ C2 xuống B1; nếu không match thì dùng average word length, cuối cùng default B1 [S15]. Đây là heuristic, không phải một CEFR classifier học máy.

## 11. Nhánh 3C — JIT mini-graph

JIT graph là graph mềm được xây ngay từ câu hiện tại, độc lập với KuzuDB [S14].

Thuật toán:

1. Regex lấy các từ viết hoa làm entity (không dùng model NER).
2. Nếu không có entity nào, graph rỗng.
3. Deduplicate, cắt theo `max_nodes`.
4. Nối các entity kề nhau thành directed edges.
5. Quan hệ là text giữa hai entity nếu có preposition và đủ ngắn; nếu không là `related_to/contextual_link`.
6. Serialize JSON compact, cắt edge trước rồi node để nằm trong `max_chars`.
7. Cache in-process LRU theo normalized query và TTL.

Payload này được prepend vào `retrieved_context` dưới marker `[JIT_SOFT_GRAPH]`. Nếu feature flag tắt hoặc extractor lỗi, payload rỗng và pipeline tiếp tục.

## 12. Learner knowledge graph (learner-state overlay)

Lớp người học của TRACE-CAG là một đồ thị tri thức người học gồm hai nửa, nối với nhau lúc xử lý request chứ không lưu chung một chỗ:

| | Đồ thị khái niệm dùng chung | Trạng thái từng người học |
|---|---|---|
| Lưu ở | Kuzu trong ai-service (`Concept`, `Edge(relation)`) | Postgres của backend-service, bảng `learner_concept_states` (thuật toán `delta-fsrs-v5`: mastery = "đã học", quên chỉ nằm trong `R(t)`) |
| Chứa | khái niệm, quan hệ `related_to`, `prerequisite_of`, … | mastery, stability, error_count, `last_interacted_at` |
| Ai ghi | sync lúc khởi động từ `data/kg/*.json` | backend, qua `record_concept_observation` |
| Dùng chung giữa người học | có | không; chỉ đọc theo `user_id` |

Bảng `Mastery(User → Concept)` trong Kuzu không còn ai ghi hay đọc trong runtime (code ghi đã xoá); DDL được giữ vì `scripts/export_kuzu_mastery.py` còn đọc nó khi migrate.

### 12.1 Chỗ hai nửa gặp nhau

`_load_learner_concept_overlay` (sau `kg_diagnose_node`) chạy đúng một `batch-get` tới backend, tối đa 60 id, theo thứ tự ưu tiên: root cause của lượt này, seed, tiền đề (`prerequisite_of`) của 10 khái niệm đầu (tối đa 20 id), rồi phần đuôi của KG expansion. Chỉ phần đuôi expansion có thể bị cắt bởi giới hạn 60. Id gửi đi giữ dạng KG (`concept:grammar.x`); backend trả lời dưới đúng id đã gửi. Chỉ mục tiền đề được dựng một lần trong bộ nhớ khi KG warm (cùng chỗ với `_build_topic_members`), nên tra cứu không tốn I/O; lỗi KG trả về `prereq_reason="error"` và readiness mặc định 1.0.

`prerequisite_readiness(c)` = trung bình `mastery_probability` của những tiền đề **đã có state**. Không có tiền đề nào đo được thì không đặt (mặc định 1.0): không phạt điều chưa từng đo.

Dữ liệu tiền đề hiện có rất ít: các file KG runtime có **24** cạnh `prerequisite_of` phân biệt (21 khái niệm đích, gần như toàn `concept:grammar.*`, thêm một ít `phonology`/`skill`/`function`); 8 cạnh chạm vào 20 khái niệm của tập đóng thẻ khái niệm. Với phần lớn lượt chat, số hạng này vẫn là 1.0. Muốn nó có tác dụng cần thêm cạnh `prerequisite_of` giữa các điểm ngữ pháp/từ vựng thật sự được chẩn đoán (ưu tiên 20 id của `DIAGNOSIS_LABELS`), kèm ID đúng dạng `concept:grammar.*`.

**Cạnh tiền đề do admin duyệt.** Cạnh `prerequisite_of` mới được đề xuất và duyệt trong Admin (trang `/kg/prerequisites`, quyền `knowledge_graph`), lưu ở Postgres bảng `kg_prerequisite_edges`; chỉ cạnh `approved` có hiệu lực. ai-service không ghi chúng vào Kuzu: `kg_approved_prerequisites` kéo `GET /internal/kg/prerequisite-edges` từ backend mỗi `KG_APPROVED_PREREQ_REFRESH_SECONDS` giây (mặc định 300, `0` là tắt) rồi trộn vào bản đồ tiền đề trong bộ nhớ (`get_prerequisites` trả hợp của cạnh file và cạnh đã duyệt, cạnh file đứng trước, bỏ trùng). Lỗi mạng hay phản hồi sai thì giữ nguyên bản đồ cũ. Vì Kuzu và các file KG không đổi nên `kg_version` (băm file KG đã sync), khoá thẻ khái niệm và cache `kg:subgraph:v3:` không đổi; đừng "đồng bộ" cạnh đã duyệt vào Kuzu, mọi thẻ đã duyệt sẽ thành miss. Sau khi duyệt hoặc gỡ một cạnh, ai-service thấy thay đổi trong tối đa một chu kỳ làm mới.

### 12.2 Điểm candidate (rerank trong `retrieve_node`)

```text
forgetting_risk = 1 − R(t),  R(t) = (1 + (19/81) · t / S) ^ −0.5     # cùng đường cong FSRS với backend (S ∈ [0.25, 3650] ngày)

learner_score = 0.50 × relevance                  # fusion_score của retrieval
              + 0.25 × (1 − mastery)              # learner_concept_states[id].mastery_probability, prior 0.5
              + 0.15 × forgetting_risk            # stability_days + last_interacted_at, cùng R(t) với scheduler
              + 0.10 × recent_error               # candidate.recent_error_signal (retrieve_node đặt qua learner_overlay.recent_error_signal)
              − 0.20 × (1 − prerequisite_readiness)   # mục 12.1; 1.0 khi không đo được
```

`prerequisite_readiness` chỉ áp lên candidate có `item_id` đúng là id khái niệm KG; evidence ngoài (`ext_…`, đoạn vector) không bị ảnh hưởng. Rerank chạy với `LEARNER_STATE_MODE ∈ {read, primary}`.

### 12.3 Learner state tới LLM bằng đường nào

| Đường | Cơ chế | Văn bản vào prompt? |
|---|---|---|
| Trực tiếp | khối tham chiếu (`_reference_block`): thứ tự và tập evidence qua budget | có (nội dung evidence) |
| Trực tiếp | gợi ý "struggling" trong `_personalization_hint`: root cause có `error_count ≥ 2` và mastery < 0.55 | có (một câu) |
| Trực tiếp | profile, brief, memory, learner facts (không đến từ bảng này) | có |
| Gián tiếp | rerank (mục 12.2) quyết định evidence nào qua budget | không, chỉ đổi thứ tự/tập |
| Gián tiếp | mastery band chọn thẻ khái niệm (mục 30) | thẻ được phục vụ thì có |
| Gián tiếp | epoch của learner nằm trong khoá cache; lượt phục vụ thẻ không ghi L0 | không |

### 12.4 Số đo (`tracecag_turn_metrics`, chỉ số và cờ, không có văn bản)

| Trường | Ý nghĩa |
|---|---|
| `learner_states_found` | số khái niệm có state trong lượt (0 = overlay đọc rỗng) |
| `struggling_hint` | gợi ý "struggling" có nằm trong prompt (cùng hàm `struggling_concept` với `generate.py`) |
| `overlay_reordered` | rerank có đổi thứ tự của evidence qua budget (so trước/sau rerank, cắt ở budget) |
| `prereq_known` / `prereq_min_readiness` | số khái niệm có ít nhất một tiền đề đo được / readiness thấp nhất |
| `prereq_reason`, `prereq_ms` | `null` hoặc `error`; thời gian tra chỉ mục tiền đề |
| `reference_chars` | độ dài khối tham chiếu (`retrieved_context`) |
| `learner_state_ms`, `learner_state_degraded`, `learner_state_reason`, `learner_state_late_reason` | độ trễ và tình trạng đọc backend; mã lý do khi degraded, chỉ từ tập đóng `DEGRADED_REASONS` + `http_<status>` (`learner_state_client.degraded_reason_code`), không văn bản. `learner_state_reason` là lần đọc cuối trong `kg_diagnose` (lượt cache hit: lần đọc epoch ở `input_node`; một epoch degraded rồi overlay thành công thì không còn dấu vết); `learner_state_late_reason` là lần đọc muộn trong `retrieve_node` |

Lỗi "overlay đọc 0 dòng cho mọi người học" (phát hiện 2026-11-30) giờ hiện ngay ở `learner_states_found`.

### 12.5 Cách đánh giá

- Quan sát: `python -m scripts.report_learner_overlay_metrics --since <ngày> [--json]` (chỉ đọc) in tỉ lệ lượt có state, có gợi ý struggling, có đổi thứ tự evidence, có tín hiệu tiền đề, kèm phân vị độ trễ.
- Nhân quả (ablation): so `LEARNER_STATE_MODE=off` với `read` trên cùng bộ lượt (các nhánh của tutor benchmark), cùng model và cùng seed; đo chất lượng trả lời bằng judge mù A/B như `eval_concept_cards.py`. Chỉ số quan sát ở trên cho biết overlay *có chạm* prompt hay không; chỉ ablation mới nói nó có *làm tốt hơn* hay không.

#### Chạy ablation

Từ `ai-service/`, chạy lần lượt (lệnh thứ hai mới tốn quota Groq):

```bash
python scripts/eval_learner_overlay_ablation.py
python scripts/eval_learner_overlay_ablation.py --run --resume --max-tokens-total 150000
```

Dùng số token ước tính trong báo cáo dry-run của phiên bản đang chạy. Mỗi org key Groq chỉ có 200k token/ngày trên qwen và key prod dùng chung với chat thật, nên **không chạy một mạch**: chạy ngoài giờ cao điểm với trần 150k mỗi ngày rồi lặp lại `--resume` các ngày sau, dừng nếu log báo 429 TPD; ưu tiên key không phải key prod. Dry-run (2026-12-10): 120/120 ngữ cảnh khác nhau, trong đó 80 chỉ khác thứ tự và 40 khác tập evidence (`evidence_order_only`, `evidence_set_differs`).

JSONL `scripts/eval_learner_overlay/results.jsonl` lưu người học giả lập, lượt, prompt và kết quả từng nhánh; báo cáo ở `scripts/eval_learner_overlay/results.report.json`. Mặc định 40 người × 3 lượt, seed 42; dùng tập ứng viên KG cố định, loader/rerank/prompt thật, tắt card/cache/vector/external và không gọi backend. Id tập đóng thiếu trong KG bị loại và ghi rõ. Có thể thêm `--kuzu-copy --kuzu-source /đường/dẫn/kuzu_runtime.db` vào **cả hai lệnh** để lấy khái niệm từ bản sao tạm (không mở DB gốc).

Đăng ký trước: bootstrap ghép cặp 10.000 lần, seed 42; `pass` khi cận dưới CI95 của (win rate READ − OFF) > −0,05, ít nhất 30 cặp và toàn bộ lượt đã chấm. Mã thoát 0 = pass, 1 = fail, 2 = chưa kết luận (kể cả dry-run). Hết ngân sách/quota thì chạy lại lệnh thật với `--resume`; trần token áp dụng cho mỗi lần chạy, câu trả lời đã lưu không bị tạo lại. Xem thêm `contexts_differ_share` và `prompts_differ`: overlay không đổi gì thì hòa không phải bằng chứng cải thiện. Judge cùng họ model với answerer; đây chỉ là chốt chống hồi quy trên dữ liệu `synthetic`, chưa chứng minh dạy tốt hơn.

#### Thử nghiệm r5-v2

Mỗi người học giả lập chỉ có một lượt ở kỹ năng yếu. Lệnh sau chạy ngoại tuyến, dùng tệp riêng để không ghi đè dữ liệu r5-v1.

```bash
python scripts/eval_learner_overlay_ablation.py --protocol r5-v2 --null-control --output scripts/eval_learner_overlay/v2.jsonl
```

Nhóm đối chứng chỉ đảo thứ tự các dòng khái niệm liên quan. Báo cáo ghi rõ số cặp thực hiện được và cảnh báo nếu khoảng tin cậy của chênh lệch không chứa 0. Kết quả chính là `inconclusive` nếu thiếu bằng chứng chấm hai chiều, tỷ lệ phán quyết trái ngược vượt 25%, hoặc nhóm đối chứng được yêu cầu nhưng không có cặp nào chạy được. Để tiếp tục, giữ nguyên tham số, thêm `--resume --run` và đặt giới hạn token cho lần chạy đó.

## 13. Bước 4 — routing sau diagnosis

```text
confidence < 0.5
  → ask_clarify_node

explicit native-language request
  → vietnamese_node

level ∈ {A1, A2} và có error
  → vietnamese_node

còn lại
  → retrieve_node
```

### 13.1 Clarify branch

Clarify dùng ModelGateway chat tạo câu hỏi ngắn để user chọn correction/explanation/practice. Nếu lỗi, dùng fixed English text. Đồng thời có native hint theo Vietnamese/Japanese/Korean/Chinese. Branch đặt `strategy=ask`, `path=fast` và kết thúc graph [S4].

### 13.2 Native hint branch

Thứ tự:

1. Qwen qua ModelGateway;
2. Gemini fallback;
3. predefined localized strings.

Hint chỉ bổ sung; câu trả lời chính vẫn được tạo ở `generate_node`. Sau node này pipeline luôn đi retrieval [S4].

## 14. Bước 5 — hybrid retrieval

`retrieve_node` thực hiện các stage sau [S7].

### 14.1 Budget mặc định

```text
KG stage     120 ms
vector stage  80 ms
fusion stage  40 ms
```

Các giá trị lấy từ env. Vector task được start trước stage graph-local để chạy đồng thời. Khi await, timeout là phần còn lại của vector budget tính từ đầu retrieve; quá hạn thì cancel và bỏ toàn bộ vector result.

### 14.2 Stage 1 — graph-local evidence

Candidate nguồn:

- diagnosis root causes, depth 0;
- expanded KG nodes;
- `query_concepts()` top-k mặc định 8;
- diagnosis error/correction snippets.

KG query top-k có in-process LRU TTL mặc định 900 giây, max 200 entries. Node được pack theo token budget gần đúng, mặc định 160 tokens [S7][S8].

### 14.3 Stage 2 — dense concept retrieval

`RetrievalServiceV3` warm concept embeddings vào:

```python
Dict[concept_id, np.ndarray]
```

Không có Qdrant/FAISS/Chroma/Pinecone ở đường production này [S11].

Embedding chain [S12]:

1. local `all-MiniLM-L6-v2` chạy bằng ONNX Runtime (`services/onnx_encoder.py`, 256 token, mean pooling);
2. deterministic 384-d hash embedding fallback, chỉ ở development/test.

Model được tải lúc build image với revision và sha256 cố định (`scripts/download_minilm.py`); local chạy script này một
lần. Ở production thiếu model thì log ERROR lúc khởi động và lời gọi embedding báo lỗi (không dùng hash). Đổi runtime
hoặc weights phải qua `scripts/compare_embeddings.py` và đổi `ENCODER_ID` (khoá của vector cache).

Tất cả vector được L2-normalize; cosine similarity là dot product.

#### Topic routing

Query được embed một lần. Matrix multiply với embedding các `topic:*` node:

```text
best similarity >= 0.40 → route top 2 topics
```

Nếu route được, retrieval chỉ scan members của topic subgraph và bỏ centrality/community pruning để không làm loãng topic [S11].

#### Corpus-wide vector path

Nếu không route topic:

1. Kuzu expansion 1 hop từ seeds;
2. scan embedding của tất cả concept;
3. lọc similarity `< 0.3`;
4. giữ vector top 10;
5. centrality rerank;
6. community diversity prune còn tối đa 5.

Dense similarity:

```text
sim(q, c) = dot(normalize(E(q)), normalize(E(c)))
```

#### Graph analytics rerank

NetworkX tính [S11]:

```text
centrality = 0.3 × degree
           + 0.3 × betweenness
           + 0.4 × PageRank

retrieval_score = 0.7 × semantic
                + 0.3 × analytics_score
```

Betweenness sampling tối đa 500 node trên graph lớn. Comment nói “Louvain”, nhưng implementation community detection thực tế dùng `greedy_modularity_communities`; trên graph >3000 node nó bỏ clustering và gán mỗi node một community riêng [S11].

#### Dense fallback

Nếu `RetrievalServiceV3` lỗi, node gọi ModelGateway MiniLM similarity trên labels của seed/expanded concepts. Threshold mặc định 0.3; rapid/confident có thể 0.35 [S7].

### 14.4 Stage 3 — external document/Web L2

Kích hoạt khi:

- evidence hiện có `< 3`; hoặc
- query có từ thời gian thực như `latest`, `today`, `news`, `mới nhất`, `hôm nay`.

#### Local docs ingestion

`DocumentIntelligenceService` đọc `.md/.txt` từ `ai-service/data/external_docs` (đường dẫn tuyệt đối, `DEFAULT_DOCS_PATH`) [S21]. Chunking:

```text
split bằng hai newline
bỏ chunk < 40 ký tự
chunk_id = MD5(content)
embed từng chunk
giữ content/vector/source/hit_count trong list RAM
```

Không có overlap, tokenizer-aware chunk size, persistent vector index hay ANN index.

#### Local retrieval

```text
score = dot(query_vector, chunk_vector)
chỉ nhận score > 0.70
sort giảm dần
top_k = 3
```

#### Web fallback

Chỉ `topic_preloader` (story gắn tag tin tức, thời tiết, real-time; câu truy vấn do server viết) gọi `query_l2`. Nếu local best score `< 0.65`, gọi Tavily, max 3 results. Web content được đưa qua cùng paragraph chunking rồi query lại. Nếu re-query vẫn rỗng, trả raw web content với score fallback `0.55` [S21].

Tin nhắn của learner không bao giờ lên web: retrieve chỉ gọi `query_local` khi có dưới 3 evidence, bọc timeout 5 giây [S7].

### 14.5 Fusion score

Candidate thường được chấm [S7]:

```text
s_kg  = 1 / (1 + graph_depth)
s_vec = cosine similarity
s_rec = exp(−0.01 × turns_ago)

fusion = 0.5 × s_kg
       + 0.3 × s_vec
       + 0.2 × s_rec
```

Nếu tổng retrieval budget đã quá hạn, candidate chưa có fusion score dùng `vec_sim` trực tiếp.

### 14.6 Online pairwise ranker

Sau static fusion, optional online ranker dùng pairwise logistic learning [S13]. Feature gồm:

- base/fusion score;
- body/title lexical overlap;
- anchor coverage/title phrase/title recall;
- KG proximity;
- vector, graph, memory, recency signals;
- external evidence penalty.

Scoring là sigmoid của linear combination; adaptive mode thêm exploration bonus kiểu UCB:

```text
bonus = exploration × sqrt(log(total_updates + 2) / (item_seen + 1))
```

Sau generation, response support tạo weak labels để update cặp positive/negative bằng logistic gradient + L2 penalty.

### 14.7 Evidence budget và context assembly

Production mặc định:

```text
base budget = 5
max budget  = 9
```

Question complexity tăng budget; rapid mode có thể giảm 1, trừ multi-hop. Benchmark arm có declared budget thì giá trị đó thắng hoàn toàn [S24].

Top evidence được ghi thành `retrieval_trace` gồm id/title/text/rank/score. Context cuối:

```text
retrieved_context = join(top_evidence.text, "\n")
```

Nếu có JIT soft graph, prepend:

```text
[JIT_SOFT_GRAPH]
<compact JSON>

<retrieved evidence>
```

Retrieval tạo `evidence_version`, `source_version` và dependency record phục vụ cache certificate [S7].

## 15. Bước 6 — grounded generation

### 15.1 Chọn strategy

```text
intent == explain và fluency > 0.7 → socratic
không error                         → praise
1–2 errors                         → feedback
>2 errors                          → scaffold
```

Diagnosis prompt hiện giới hạn tối đa 2 lỗi, nên `scaffold` chủ yếu có ý nghĩa với state từ nguồn khác/legacy [S22].

### 15.2 Difficulty ramp

```text
turn < 3 hoặc previous overall < 0.50 → gentle
turn < 8 hoặc previous overall < 0.70 → standard
còn lại                              → challenging
```

### 15.3 Prompt assembly

System prompt gồm:

1. topic-specific prompt hoặc persona Lexi;
2. learner CEFR + difficulty;
3. profile facts, goal, interest, memory, session recap;
4. persistent weak-concept hint;
5. `Knowledge Graph Context` — tên này chứa toàn bộ KG/vector/external/JIT context;
6. strategy/correction directive;
7. native-language hint;
8. history: mới nhất trước, tối đa 12 message và `TRACECAG_HISTORY_TOKEN_BUDGET` (2000) token, ít hơn khi phần còn lại đã gần đầy quota một phút của key;
9. current user input.

Chữ của learner hoặc của model nằm trong system prompt (session recap, span/correction/explanation của lỗi, loại lỗi hay gặp trong `common_errors`, goal của partner) đi qua `untrusted.inline_quote`: một dòng, không thẻ, có giới hạn độ dài, nên không mở được section riêng. `native_hint` được giữ nhiều dòng nhưng bỏ dòng bắt đầu bằng `---` và thẻ, tối đa `NATIVE_HINT_MAX_CHARS` (1200) ký tự; nó được cache cùng entry nên cũng được phát lại khi hit.

Nếu user hỏi một câu, prompt bắt buộc trả lời trước rồi mới correction. Nếu user không hỏi và không lỗi, prompt yêu cầu phản hồi như conversation partner, không chấm điểm [S22].

### 15.4 Generation policies

| Policy | Hành vi |
|---|---|
| `auto` | LLM provider chain |
| `extractive` | deterministic/extractive fallback, không gọi tutor LLM |
| `template` | deprecated alias của `extractive` |
| `skip` | graph chuẩn bị raw state; SSE caller tự stream LLM |

### 15.5 Provider selection thực tế

Non-streaming production [S22]:

1. optional local llama.cpp KV path nếu `TRACECAG_ENABLE_LOCAL_LLAMA_KV` bật;
2. Groq, rồi Gemini nếu Groq không trả lời (tuần tự, không còn race);
3. Ollama timeout 15 giây, chỉ khi `OLLAMA_ENABLED` (prod tắt);
4. cuối cùng `SAFE_TUTOR_FALLBACK`.

LLM client dùng persistent HTTP/2 clients, RPM/TPM pacing, per-key lock, retry 429 và provider cooldown [S23]. Qwen trên Groq được đặt `reasoning_effort="none"` cho production structured/concise output.

### 15.6 Next action và overall score

```text
socratic → ask
0 error  → continue
1–2      → hint
>2       → correct
```

Overall score [S15]:

```text
overall = 0.40 × grammar
        + 0.30 × fluency
        + 0.30 × CEFR_vocab_numeric
```

CEFR numeric: A1=.10, A2=.25, B1=.45, B2=.65, C1=.85, C2=1.0.

### 15.7 Action plan

Nếu có errors hoặc intent practice, `ContentAutoGenerator` tạo grammar drill hoặc vocabulary exercise, rồi gắn vào `action_plan`. Service `cag_service.py` này là content auto-generation; nó không phải core TRACE-CAG retrieval engine [S22].

### 15.8 Cache write

Sau response hợp lệ:

- KG/rule flow: ghi structured response entry mặc định;
- external L2 flow: chỉ ghi khi external chunk `hit_count >= 3`;
- safe fallback không cache.

TTL:

```text
có diagnosis errors → 3600 giây
không errors        → 1800 giây
```

Điểm cần hiểu đúng: “promote external chunk to L1” trong log không tạo một Redis vector knowledge store riêng. Code gọi `_write_cache_entry()` để cache toàn bộ response artifact gắn với evidence [S5][S22].

## 16. Bước 7 — format output

`_format_response()` recompute các metric để cache-hit và slow-path có schema nhất quán [S1].

### 16.1 Response chính

```json
{
  "tutor_response": "...",
  "corrections": [
    {
      "error": "...",
      "correction": "...",
      "type": "...",
      "explanation": "..."
    }
  ],
  "linked_concepts": ["..."],
  "weak_concepts": ["..."],
  "action_plan": [],
  "native_hint": null,
  "pronunciation_tip": null,
  "scores": {},
  "action": {},
  "metadata": {},
  "audio": null
}
```

### 16.2 Text quality metrics

- WER bằng word-level Levenshtein giữa input và corrected text;
- correction count;
- errors per 100 words;
- type-token ratio.

### 16.3 Retrieval metrics

Chỉ có ý nghĩa khi benchmark gắn `is_relevant`:

- Precision@K;
- Recall@K;
- NDCG@K;
- MRR.

Production thường trả các giá trị retrieval metric `null` vì không có gold relevance [S15].

### 16.4 Metadata vận hành

Bao gồm latency, TTFT, models, path, cache hit/decision/layer/risk, adaptive profile, tokens saved, diagnosis intent, số KG node, retrieval trace/meta và graph update.

## 17. Bước 8 — hậu xử lý ngoài graph

Lexi Chat tiếp tục [S17]:

1. sanitize response và ngôn ngữ;
2. optional TTS;
3. lưu user + assistant messages vào MongoDB;
4. update session store;
5. append ConversationCache Redis;
6. lưu self-stated facts;
7. persist learner observations qua durable spool;
8. trả `LexiChatResponse`.

Nếu primary pipeline raise exception, caller retry với:

```text
cache_policy      = off
retrieval_policy  = rapid
diagnosis_policy  = rules
generation_policy = auto
conversation_history = []
```

Nếu retry cũng fail, trả safe fixed response [S17].

## 18. Streaming SSE khác non-streaming thế nào?

Streaming không stream trực tiếp toàn bộ LangGraph [S18]:

1. gửi `thinking`, sau đó heartbeat;
2. gọi `analyze_for_streaming(generation_policy="skip")` để chuẩn bị cache/KG/diagnosis/retrieval;
3. cache hit: chia cached response thành word chunks;
4. cache miss: `build_generation_prompt()` rồi `stream_llm_tokens()`;
5. `ReplyStreamer` (`lexi_reply_stream.py`) phát dần phần đầu đã sanitize mà bản sanitize toàn văn không thể sửa lại (kết thúc ở khoảng trắng, không còn `<think>`/fence/`**` mở); gặp leak hoặc marker thì ngừng preview, `done` mang bản cuối `sanitize_lexi_response(toàn văn)`;
6. tự update online ranker và write cache;
7. TTS sau text chunks;
8. persist và gửi `done` event.

Event contract:

```text
thinking → heartbeat* → chunk* → done
                         └──────→ error nếu unrecoverable
```

Client thấy chữ trong lúc model còn sinh; bản giữ lại luôn là bản sanitize toàn văn trong `done`.

## 19. Benchmark/public-QA branch

Nhánh benchmark tái sử dụng StateGraph nhưng thay đổi dữ liệu và thuật toán ở diagnosis, retrieval và generation.

### 19.1 Corpus construction

Mỗi distinct `(title, text)` passage trong dataset là một document. Không chunk tiếp theo token. Embedding corpus cache thành `.npy` theo content-derived corpus version [S25].

### 19.2 Shared hybrid retriever

```text
BM25(title + text)
       +
MiniLM dense similarity
       ↓
Reciprocal Rank Fusion, k=60
       ↓
top 50
       ↓
CrossEncoder ms-marco-MiniLM-L-6-v2
       ↓
top-k shortlist
```

Dense search vẫn là NumPy matrix multiplication, không phải vector DB [S25].

### 19.3 Candidate ranking trong TRACE-CAG

Benchmark candidate có lexical features, query anchors, candidate bridge graph và 2 vòng memory propagation [S24]:

- edge 1.0 nếu title B xuất hiện nguyên văn trong body A;
- edge 0.4 nếu title-token overlap đạt threshold;
- seed là top-2 lexical candidate;
- graph score = `0.7 × seed_bridge + 0.3 × degree`;
- memory propagation dùng `0.15` self-retention và `0.85` truyền qua outgoing edges, chạy 2 vòng.

Graph-ranker final score cộng base lexical, graph, memory, query coverage và title/anchor features. Multi-hop selector cố chọn evidence đa dạng/đủ coverage.

### 19.4 IRCoT

IRCoT chỉ dùng benchmark multi-hop, không dùng production chat [S26]. Mỗi round:

1. LLM đọc question + current passages và xuất một bridge entity;
2. search bridge entity trong full corpus hoặc candidate pool;
3. kiểm tra bridge contract: entity có anchor ở question/base context và passage mới có title/content match;
4. prepend bridge passages;
5. reader trả lời trên context augmented;
6. có thể lặp thêm round nếu arm khai báo.

### 19.5 Benchmark reader

- context được cắt theo arm-declared window;
- optional IRCoT augmentation;
- provider reader sinh short answer;
- postprocess loại prose/thinking và ép answer granularity;
- grounding/quality gate quyết định cache eligibility;
- usage ledger ghi mọi provider call.

## 20. Các cache khác nhau trong hệ thống

| Cache | Key/Scope | Dữ liệu | TTL/giới hạn |
|---|---|---|---|
| External request cache | request id | idempotent API response | 600s |
| Conversation cache | session | chat turns | Redis policy riêng |
| L0 response cache | user HMAC + exact query + level | full response artifact | 30–60 phút |
| L1 bucket cache | user + state/concept/entity/relation | near-hit response candidates | cùng entry TTL |
| KG subgraph cache | seed set + CEFR + traversal budget | expanded nodes/paths | 30 phút |
| KG top-k query cache | query + level + top-k | lexical concept hits | mặc định 900s |
| JIT graph cache | normalized query | compact soft graph | env-configurable LRU/TTL |
| Concept embedding cache | process singleton | NumPy vectors | process lifetime |
| External docs index | process singleton | chunks + vectors + hit count | process lifetime |
| Benchmark embedding cache | corpus version + model | `.npy` matrix | persistent file |

## 21. Failure/degradation matrix

| Failure | Hành vi |
|---|---|
| Redis profile/history | tiếp tục với request/default context |
| learner-state epoch unavailable | personalized cache bypass |
| KuzuDB/KG expansion lỗi | empty KG result |
| local diagnosis model lỗi | Groq, rồi regex rules |
| JIT graph không có entity | empty graph |
| RetrievalServiceV3 lỗi | MiniLM gateway fallback |
| vector stage timeout | cancel và dùng graph/local evidence |
| Tavily thiếu key/lỗi | bỏ external evidence |
| Groq tutor lỗi | Gemini race/remaining result |
| Groq + Gemini lỗi | Ollama |
| mọi tutor model lỗi | safe tutor fallback, không cache |
| clarify/native model lỗi | predefined/fixed response |
| primary Lexi pipeline raise | degraded retry |
| degraded retry raise | safe fixed response |
| TTS lỗi | text response vẫn trả bình thường |

## 22. Cấu hình quan trọng

### Core feature flags

| Setting/env | Default trong code | Ý nghĩa |
|---|---:|---|
| `KG_ENABLED` | true | bật Kuzu KG |
| `KG_EXPANSION_ENABLED` | true | bật best-first expansion |
| `KG_MASTERY_TRAVERSAL` | false | mastery-aware traversal |
| `KG_DIAGNOSIS_BRIDGE` | off | `off | map | closed` |
| `TRACECAG_CONCEPT_CARD_MODE` | shadow | `off | shadow | on`; thẻ khái niệm dùng chung trong `retrieve_node`. shadow chỉ ghi hit/miss, không đổi `retrieved_context`; on phục vụ thẻ `approved` |
| `KG_SUBGRAPH_CACHE_TTL_SECONDS` | 604800 | TTL của khoá Redis `kg:subgraph:v3:` (khoá mang `kg_content_version`) |
| `LEARNER_STATE_MODE` | off | `off | shadow | read | primary` |
| `LEARNER_STATE_DEADLINE_MS` | 80 | learner-state request budget |
| `EMBEDDING_MODEL` | MiniLM-L6-v2 | local embedding model |
| `TRACECAG_ENABLE_JIT_MINIGRAPH` | env | bật JIT graph |
| `TRACECAG_ENABLE_LOCAL_LLAMA_KV` | false | local KV generation path |

### Retrieval/cache defaults

| Env | Default |
|---|---:|
| `TRACECAG_PCC_TAU_REUSE` | 0.25 |
| `TRACECAG_PCC_TAU_PATCH` | 0.55 |
| `TRACECAG_KG_TOPK` | 8 |
| `TRACECAG_KG_CONTEXT_TOKEN_BUDGET` | 160 |
| `TRACECAG_KG_QUERY_CACHE_TTL_SECONDS` | 900 |
| `TRACECAG_RETRIEVE_BUDGET_KG_MS` | 120 |
| `TRACECAG_RETRIEVE_BUDGET_VECTOR_MS` | 80 |
| `TRACECAG_RETRIEVE_BUDGET_FUSION_MS` | 40 |
| `TRACECAG_EVIDENCE_BUDGET_BASE` | 5 |
| `TRACECAG_EVIDENCE_BUDGET_MAX` | 9 |

## 23. Những điểm dễ hiểu nhầm hoặc cần lưu ý

### 23.1 Không có vector DB production

Có vector embeddings và dense search, nhưng index là dict/matrix NumPy trong process. KuzuDB là graph DB. Benchmark lưu matrix `.npy`. Không thấy Qdrant, Pinecone, Chroma, Weaviate, Milvus, pgvector hay FAISS trong dependency/runtime hiện tại.

### 23.2 “Knowledge Graph Context” là tên rộng

Prompt section này có thể chứa diagnosis, KG, dense concept hits, external web chunks và JIT soft graph; không phải tất cả dòng đều xuất phát từ KuzuDB.

### 23.3 Community algorithm comment lệch code

Docstring nói Louvain nhưng code gọi NetworkX greedy modularity; graph lớn hơn 3000 node thì community detection bị skip.

### 23.4 Provider chain comment lệch code

Đã sửa: non-streaming chạy tuần tự Groq → Gemini (→ Ollama chỉ khi bật), khớp docstring; streaming thử Groq stream rồi Gemini fallback.

### 23.5 External “promotion” là response caching

Chunk có hit count cao làm toàn response đủ điều kiện cache; chunk vector không được chuyển sang một Redis vector index riêng.

### 23.6 Relative external-doc path

Đã sửa: `DEFAULT_DOCS_PATH` là đường dẫn tuyệt đối tính từ file (`ai-service/data/external_docs`), không còn phụ thuộc working directory.

### 23.7 Nominal retrieval budget không bao trùm toàn bộ external stage

KG/vector/fusion có budget riêng, nhưng external L2 dùng timeout 5 giây. Do đó latency thực tế của retrieve có thể lớn hơn tổng 240 ms nominal.

### 23.8 TTS không nằm trong StateGraph production

Đã sửa: `tts_node` (không được graph nối tới) đã bị xóa; Lexi Chat caller thực hiện TTS sau output text.

## 24. Sequence chi tiết của một turn production cache miss

```mermaid
sequenceDiagram
    participant U as User
    participant API as Lexi Chat API
    participant O as AIOrchestrator
    participant G as LangGraph
    participant R as Redis/Learner State
    participant K as KuzuDB
    participant D as Diagnosis LLM
    participant J as JIT Graph
    participant V as Vector Retrieval
    participant W as External Docs/Tavily
    participant L as Tutor LLM
    participant DB as Mongo/Observation

    U->>API: text hoặc voice
    opt voice
        API->>API: STT → transcript
    end
    API->>API: learner card + memory + recap
    API->>O: process(user_input, profile, history)
    O->>G: analyze / ainvoke
    G->>R: profile/history/epoch
    G->>R: L0/L1 cache lookup + certificate check
    R-->>G: cache miss
    par KG expansion
        G->>K: seed + best-first 2 hops
        K-->>G: concepts/paths
    and Diagnosis
        G->>D: grammar/intent JSON
        D-->>G: errors/scores/root causes
    and JIT extraction
        G->>J: query entities
        J-->>G: compact soft graph
    end
    G->>R: batch learner concept states
    par Graph-local retrieval
        G->>K: lexical top-k
    and Dense retrieval
        G->>V: query embedding + topic/corpus scan
    end
    opt evidence thiếu
        G->>W: local chunks
        W-->>G: chunks
    end
    G->>G: fusion + online ranker + learner overlay
    G->>L: persona + history + grounded context
    L-->>G: tutor response
    G->>R: write certified response artifact
    G-->>O: formatted response
    O-->>API: corrections, concepts, scores, metadata
    API->>DB: messages + facts + observations
    opt TTS enabled
        API->>API: synthesize audio
    end
    API-->>U: JSON hoặc SSE done
```

## 25. Bản đồ file theo trách nhiệm

| File | Trách nhiệm |
|---|---|
| `trace_cag/graph.py` | compile graph, analyze, format response |
| `trace_cag/state.py` | state schema và defaults |
| `trace_cag/edges.py` | conditional routing |
| `trace_cag/nodes_v2.py` | input, KG, diagnosis, JIT wrapper, native, clarify |
| `trace_cag/cache_utils.py` | `cache_gate_node`: reuse, patch or full |
| `trace_cag/cache_keys.py` | intent, concepts, scope, cache key, bucket |
| `trace_cag/cache_certificates.py` | fingerprint, certificate, L1 signature, patch |
| `trace_cag/cache_store.py` | L0/L1 read/write, bucket versions, invalidation |
| `trace_cag/l1_state_cache.py` | pure SCAR decision/risk |
| `trace_cag/dependencies.py` | dependency/version tokens |
| `trace_cag/invalidation.py` | reverse invalidation |
| `trace_cag/retrieve.py` | evidence collection/fusion/context |
| `trace_cag/retrieval_ranker.py` | online pairwise ranker |
| `trace_cag/generate.py` | prompts, provider chain, response/cache/action plan |
| `trace_cag/llm_client.py` | HTTP pool, RPM/TPM, retry/cooldown |
| `trace_cag/evaluation_agent.py` | CEFR/overall/text/retrieval metrics |
| `trace_cag/benchmark/*` | adaptive, ranking, QA/IRCoT, quality gates |
| `kg_service_v3.py` | Kuzu schema, seed/index, graph traversal |
| `retrieval_service_v3.py` | dense retrieval + graph analytics rerank |
| `embedding_service_v3.py` | Gemini/MiniLM/hash embeddings |
| `graph_analytics.py` | centrality/community calculations |
| `document_intelligence.py` | local docs + Tavily L2 |
| `jit_graph_service.py` | regex query mini-graph |
| `learner_overlay.py` | personalized mastery/forgetting rerank |
| `orchestrator.py` | lifecycle + public facade |
| `lexi_chat_service.py` | STT, context, call pipeline, stream, TTS |
| `lexi_turn_store.py` | session ownership, idempotency claims, persisting a turn |
| `lexi_turn_hints.py` | recap, learner card, suggested practice |
| `lexi_chat_schemas.py` | request and response models |

## 26. Kết luận kiến trúc

TRACE-CAG production là một **cache-first, graph-grounded, hybrid-retrieval tutor pipeline**. “CAG” ở đây không chỉ là nhét toàn bộ document vào context. Fast path tái sử dụng response artifact khi state certificate an toàn; slow path reconstruct context từ learner state + Kuzu topology + lexical/dense evidence + optional external knowledge, rồi mới sinh câu trả lời.

Mô hình lưu trữ hiện tại:

```text
KuzuDB             → topology/concepts
Redis              → profiles, conversations, response artifacts, subgraph cache
PostgreSQL/backend → durable learner concept state
MongoDB            → chat/session persistence
NumPy RAM          → concept/external-doc embeddings
.npy files         → benchmark corpus embeddings
```

Đặc trưng nổi bật nhất không phải vector database mà là sự kết hợp của:

1. certified cache reuse;
2. CEFR/mastery-aware graph expansion;
3. multi-signal evidence fusion;
4. learner-state personalization;
5. graceful degradation ở gần như mọi external dependency.

## 27. Nguồn mã đã đối chiếu

- **[S1]** `ai-service/api/services/trace_cag/graph.py:40-421` — StateGraph, analyze, formatter, streaming preparation.
- **[S2]** `ai-service/api/services/trace_cag/state.py:12-380` — state schema và initial state.
- **[S3]** `ai-service/api/services/trace_cag/edges.py:12-87` — routing predicates.
- **[S4]** `ai-service/api/services/trace_cag/nodes_v2.py:121-1305` — input, seeds, KG, diagnosis, concurrent wrapper, native/clarify/TTS.
- **[S5]** `ai-service/api/services/trace_cag/cache_{keys,certificates,store,utils}.py` — fingerprint, certificate, key/bucket, L0/L1, patch và write.
- **[S6]** `ai-service/api/services/trace_cag/l1_state_cache.py:14-200` — SCAR weights, hard gates và ternary decision.
- **[S7]** `ai-service/api/services/trace_cag/retrieve.py:53-705` — hybrid retrieval, external L2, fusion và context.
- **[S8]** `ai-service/api/services/trace_cag/kg_utils.py:31-85` — query cache và token-budget packing.
- **[S9]** `ai-service/api/services/kg_service_v3.py:242-665,1060-1127` — schema, sources, concept cache, TF-IDF và lexical top-k.
- **[S10]** `ai-service/api/services/kg_service_v3.py:703-856` — PedWeight best-first expansion và Redis subgraph cache.
- **[S11]** `ai-service/api/services/retrieval_service_v3.py:46-476`; `ai-service/api/services/graph_analytics.py:66-264` — vector retrieval, topic routing, centrality/community.
- **[S12]** `ai-service/api/services/embedding_service_v3.py:23-169` — embedding chain.
- **[S13]** `ai-service/api/services/trace_cag/retrieval_ranker.py:20-185`; `ai-service/api/services/learner_overlay.py:32-90` — online ranker và learner rerank.
- **[S14]** `ai-service/api/services/jit_graph_service.py:29-320` — JIT entity graph.
- **[S15]** `ai-service/api/services/trace_cag/evaluation_agent.py:15-347` — CEFR, scoring và metrics.
- **[S16]** `ai-service/api/services/orchestrator.py:57-275` — lifecycle và public process facade.
- **[S17]** `ai-service/api/services/lexi_chat_service.py` (`run_lexi_pipeline`), `lexi_turn_store.py` — non-streaming product pipeline và persistence.
- **[S18]** `ai-service/api/services/lexi_chat_service.py` (`_stream_lexi_chat`); `ai-service/api/routes/lexi_chat.py:257-339` — SSE path.
- **[S19]** `ai-service/api/routes/integration_trace_cag.py`; `ai-service/api/services/trace_cag/external_request_cache.py:17-44` — integration API và idempotency.
- **[S20]** `ai-service/api/services/trace_cag/dependencies.py:18-84`; `ai-service/api/services/trace_cag/invalidation.py:32-124` — dependency certificates và invalidation.
- **[S21]** `ai-service/api/services/document_intelligence.py:17-157` — chunking/local/web document retrieval.
- **[S22]** `ai-service/api/services/trace_cag/generate.py:69-912` — personalization, prompt, generation, action plan và cache write.
- **[S23]** `ai-service/api/services/trace_cag/llm_client.py:37-285`; `provider_state.py:13-47` — provider pacing/retry state.
- **[S24]** `ai-service/api/services/trace_cag/benchmark/ranking.py:353-891`; `adaptive.py:28-305` — benchmark graph ranking, evidence budget, learned/adaptive controls.
- **[S25]** `ai-service/model-development/benchmark/tracecag_bench/corpus.py:33-260`; `runtime/ai_service.py:66-165` — corpus retriever và injection vào pipeline.
- **[S26]** `ai-service/api/services/trace_cag/benchmark/qa_generation.py:574-1373` — IRCoT, reader, postprocess và quality flow.

## 28. Khoảng trống cần kiểm chứng khi triển khai

- Giá trị env production có thể khác defaults trong tài liệu; cần dump config ở container để xác nhận feature nào đang bật.
- Hiệu quả của community rerank trên production graph lớn bị giới hạn vì community detection bị skip trên >3000 nodes.
- Patch path cần benchmark production riêng vì certificate thường không khai báo patchable slots.
- Embedding cloud/local phải đồng nhất dimension trong cùng process; code có fallback khi dot-product shape mismatch nhưng mismatch làm candidate score về 0.
- Online ranker là process-local, chưa thấy persistence weights qua restart.

## 29. Một lượt Lexi: thành phần và lỗi đã biết (A/B trên prod, 25–29/11/2026)

```
Client → Cloudflare → edge nginx → gateway nginx → ai-service (1 worker)
  [pre_handler_ms] middleware, JWT + Redis kiểm token thu hồi
  ① /lexi/stream: ownership session → idempotency → quota + is_premium (cache Redis 60 s)
  ② song song: orchestrator │ recap (Mongo, user_id) │ learner card (≤0,6 s, trừ câu hỏi về dữ liệu) │ memory (Mongo, user_id)
  ③ TRACE-CAG: input_node → KG (Kuzu, chỉ đọc) → retrieve (dense theo topic, có trọng số cấp) → diagnosis → L0/L1
  ④ build_generation_prompt → Groq; MISS: ReplyStreamer gửi bản xem trước, done.lexi_response là bản cuối
  ⑤ sau lượt: memory (allowlist), observation spool, metrics (ttft_ms, first_chunk_ms, pre_handler_ms)
```

| Lỗi | Nguyên nhân gốc | Đã sửa |
|---|---|---|
| Bịa lịch sử ("bạn đã kể về revision schedule / mock exam / mưa cả chiều") | 1.186 node `phrase:story_*` (câu ví dụ ngôi thứ nhất của file KG 06) vào prompt dưới `Knowledge Graph Context` không nhãn; không có quy tắc khi chưa có lịch sử; khối "never invent" chỉ bật theo intent, mà intent bỏ sót câu hỏi nhớ lại | Khối đổi tên thành *Reference material… the learner did NOT say these*; `phrase:` in thành `Example sentence (B2): "…"`; dòng "no record" khi memory/facts/recap/history trống; intent `recall` |
| Gọi người học bằng tên lạ (Lan, Linh, Mai) | Model tự đặt tên tiếng Việt (request mang `native_language: vi`); **không phải rò dữ liệu**: tên thật của tài khoản khác (Minh, Quang) không lần nào xuất hiện, mọi đường dữ liệu đều khoá theo user hoặc session mới | Quy tắc tên: chỉ dùng tên có trong facts/profile/memory, không tên mặc định |
| Trả lời giống nhau ở A2/B2/C1 | Cấp độ chỉ là một dòng nhãn; ramp độ khó theo số lượt; retrieval không biết cấp | Dòng hướng dẫn từ `TopicPromptBuilder.DIFFICULTY_GUIDELINES`; retrieval dense nhân `cefr_level_boost` (1,0/0,8/0,6, không áp ở đường benchmark) |
| ~1,2 s trễ ngoài TTFT server; chunk đầu của lượt miss chờ hết câu trả lời | Miss gom hết token rồi mới gửi; phần trước handler chưa được đo; `is_premium` gọi backend mỗi lượt | `ReplyStreamer`; `pre_handler_ms`; cache premium; log nginx thêm `upstream_connect_time`/`upstream_header_time` (PR riêng) |

`ttft_ms` là token đầu của provider, **không** phải lúc người dùng thấy chữ: đọc `first_chunk_ms`. Câu trả lời cũ đã nằm trong L0/L1 trước bản sửa vẫn có thể được phục vụ đến khi hết hạn.


## 30. Thẻ khái niệm (L1) v1: tập đóng, ngữ cảnh bổ sung, bộ đánh giá

- **Khoá thẻ chỉ lấy từ tập đóng 20 khái niệm** (`concept_cards.card_concepts()` = các giá trị khác `None` của `DIAGNOSIS_LABELS`). Thứ tự: root cause đầu tiên thuộc tập, rồi hạt giống KG đầu tiên thuộc tập, rồi không có (lượt đó vẫn được ghi là trượt, `card_concept_source=none`). `kg_seed_concepts[0]` thường là nút hỏi-đáp cụ thể nên không bao giờ làm khoá.
- **Thẻ là phần bổ sung**: ngữ cảnh khi phục vụ = thẻ + tối đa 3 đoạn bằng chứng nội bộ đứng đầu. Câu hỏi của người học có thể không thuộc khái niệm của thẻ.
- **Lượt đã phục vụ thẻ không ghi L0** (`cache_write_allowed` trả `False`): khoá và chứng chỉ L0 không chứa dải mastery.
- **Sinh thẻ** (`scripts/build_concept_cards.py`): 20 khái niệm × A1/A2/B1/B2 × 3 dải = 240, `lang=vi`. Ba cổng cùng qua mới `verified`: trả lời mù, `evidence_id` có trong bằng chứng KG, rubric LLM. Duyệt: `--list`, `--approve-file`, `--reject --reason`.
- **Đánh giá RQ6** (`scripts/eval_concept_cards.py`): hai cấu hình chỉ khác `retrieved_context`; mẫu tổng hợp; giám khảo mù, đảo thứ tự, hai lần; CI bootstrap ghép cặp. Ngưỡng đặt trước: cận dưới > -0,05. Giám khảo cùng họ model với bên trả lời nên có thể thiên vị.
- Mặc định vẫn `TRACECAG_CONCEPT_CARD_MODE=shadow`.

## 31. Rules and incidents moved from CLAUDE.md (cards, learner KG, startup, memory, spool)

_Moved verbatim from `CLAUDE.md` on 2026-12-24: CLAUDE.md keeps the rule, this keeps the reason. Bracketed numbers are line ranges of `CLAUDE.md` at commit `c7bb6abf`._

[714-864]

### TRACE-CAG concept cards (L1 by concept)

- L0 never hits for real users; what repeats is the *concept*. `retrieve_node` looks up a shared card keyed
  `(concept_id, level, lang, mastery band, kg_version, card-v1)` in Mongo `tracecag_concept_cards`
  (`trace_cag/concept_cards.py`); the learner's mastery band picks the card, a card holds no learner data.
- `TRACECAG_CONCEPT_CARD_MODE` defaults to `shadow`: the lookup (50 ms cap, concurrent with retrieval, misses on any
  error) is recorded in `tracecag_turn_metrics` (`card_hit`, `card_band`, `seed_concepts`) and never changes a reply.
  `on` swaps `retrieved_context` for the card, and **only `status == "approved"` is ever served**.
- **The card key comes from a closed set**: `card_concepts()` = non-None values of `DIAGNOSIS_LABELS` (20 ids). `pick_concept_with_source`
  takes the first closed-set root cause, else the first closed-set KG seed, else none (a counted miss, `card_concept_source`
  `root_cause|seed|none` in `tracecag_turn_metrics`). `kg_seed_concepts[0]` is often a one-off Q&A node and never keys a card.
- **A served card is additive**: `render_card_context` = card + at most 3 internal evidence passages, because the learner's
  question may not be about the card's concept. **A turn that served a card never writes L0** (`cache_write_allowed`): the L0
  key and certificate carry no mastery band, so a replay could hand a later band the wrong card.
- **Questions map to a concept by embedding** (`question_concept`): cosine of the learner's text (the MiniLM embedder chat
  retrieval already loaded, never a second model, and only once that singleton exists) against `CARD_CONCEPT_DESCRIPTIONS`
  (a test fails if a closed concept has none). Mapped only when `sim >= QUESTION_SIM_MIN` and margin to the runner-up
  `>= QUESTION_MARGIN_MIN`; order is root cause, question (intent ask/explain, or no root causes), seed, none. It runs under a
  40 ms bound and falls back to the old behaviour on error/timeout; `card_question_sim` is in turn metrics. Thresholds come
  from `scripts/calibrate_question_mapper.py` (precision >= 0.90 on the calibration half, reported with Wilson CIs on the
  held-out half). Hash-fallback embeddings disable mapping.
- **The card step runs after retrieval, not beside it** (2026-12-01): as a concurrent task its 50 ms Mongo bound and the
  mapper's bound expired while retrieval's MiniLM encode held the loop, so approved cards read as misses. It now reuses the query
  vector retrieval already made (`ctx.query_vec`, no second encode); only without one does it embed in a thread (150 ms). Every
  outcome has a `card_reason` (approved, status_*, no_card, no_concept, mapper_timeout, mapper_unavailable, mapper_error,
  timeout, error) and `card_lookup_ms` in turn metrics. Description embeddings warm when the retrieval singleton is built.
- **Only `root_cause` and `question` hits are ever served** (`CardLookup.servable`, `card_servable` in metrics); a `seed` hit
  is only a guess at the topic ("Hello Lexi!" seeded a card) and is measured for RQ5 in shadow and `on` alike.
- **When the mapper misses, the numbers say why**: `card_map_top/sim/margin/vec_source/flags/reason` are recorded whenever it
  ran, not only on a hit; `card_map_reason` keeps a mapper failure when a seed then picked the card (`card_reason` is then the
  lookup's own outcome). The description matrix must re-embed its own first row at cosine >= 0.95 or it is discarded
  (`mapper_bad_matrix`); a retrieval query vector with the wrong shape or non-finite values is replaced by a thread embedding
  (`mapper_bad_vector`). `scripts/probe_question_mapper.py` compares the live path with a fresh model.
- **Name**: the profile brief says `Preferred name: X`, and the prompt tells the model to use exactly it. A common Vietnamese
  family name (diacritic-insensitive list in `learner_card.py`, no "Văn") as the first token means Vietnamese order, so X is the
  last token; as the last token it means Western order, so X is the first; otherwise the last token for vi-native or Vietnamese
  letters, the first token for everyone else.
- v1 cards: `lang=vi`, levels A1/A2/B1/B2, 3 bands, 20 concepts = 240. C1/C2 miss and fall back to L2.
- Cards come from `scripts/build_concept_cards.py` (dry-run unless `--write`, which spends Groq quota). Three gates must all pass
  for `verified`: blind answer, every `evidence_id` in the KG evidence, LLM rubric (per criterion `{ok, issue}`; factual, quiz,
  personal_data and band block, `level` blocks only at A1/A2). A failing card is regenerated up to 2 more times with the
  issues fed back (`attempts`); a final failure is `rejected` with `quality.reject_reason`, and `--retry-rejected` rebuilds those only.
  The first prod run verified 19% (93 cards) with a single-shot rubric that over-blocked B1/B2 on grammar terms. `--max-tokens-total` counts real usage and stops cleanly (also on a daily-quota 429); `--resume`
  skips keys that have any document; an approved card is never rebuilt. Review: `--list --status verified --format jsonl`,
  then `--approve-file keys.txt --reviewer <name>` (verified only) or `--reject <key> --reason`. The service keeps a looked-up card
  in memory for 10 minutes but re-reads an approved one after `APPROVED_RECHECK_S` (60 s), so a reject stops serving it within a
  minute (the CLI runs in its own process and cannot clear the service's cache). The running service holds the
  Kuzu lock, so `--kuzu-copy` reads a temp copy of `kuzu_runtime.db` + `.wal` + `<db>_synced_files.json` (that file is what
  `kg_version` hashes) and prints `kg_version` to compare with the service. `kg:subgraph:v3:` keys carry the KG content version.
- `scripts/eval_concept_cards.py` (RQ6): same pipeline state, same model, only `retrieved_context` differs; synthetic learner
  messages (seed 42); blind A/B judge, order randomised and swapped, disagreement = tie; paired bootstrap CI (10,000, seed 42);
  pre-registered pass = lower bound of (win rate on - win rate off) > -0.05. The judge shares a model family with the
  answerer, so read it as a regression guard, not as proof of better teaching.

### TRACE-CAG learner knowledge graph (shared KG + per-learner state)

Shared concepts live in Kuzu, per-learner state in backend `LearnerConceptState`; they meet only per request
(`_load_learner_concept_overlay`, one batch-get, 60 ids, roots first). Full picture: `docs/TRACE_CAG_PIPELINE.md` §12.

- **Forgetting uses the backend's curve**: `learner_overlay.forgetting_risk` = `1 - R(t)`, FSRS power law with the same
  constants as `learner_state._retrievability`. The old `1 - exp(-t/S)` read the same stability on a different curve.
- **`prerequisite_readiness` defaults to 1.0**: it is set only where a prerequisite has learner state; unmeasured is never
  penalised, and a KG error leaves it unset (`prereq_reason`). Only ~24 `prerequisite_of` edges exist, so it is mostly inert.
- **`tracecag_turn_metrics` never holds text**: `learner_states_found`, `struggling_hint`, `overlay_reordered`, `prereq_*`,
  `reference_chars` are numbers/flags (`test_learner_kg.py` fails on free text). Read them with
  `scripts/report_learner_overlay_metrics.py`; a simulation of overlay value is not evidence, only the off/read ablation is.
- The Kuzu `Mastery` writer is gone (nothing read it); the table stays only for `export_kuzu_mastery.py`.

### ai-service startup — what may and may not kill it

`lifespan` in `ai-service/api/main.py` warms several optional subsystems. Losing
any one of them degrades a feature; losing the process costs chat, translate, STT
and TRACE-CAG all at once. So **every optional subsystem is wrapped**, and new
ones must be:

- Redis / Groq key pool — caught and logged. Any number of keys works; the old
  exactly-seven rule (`GROQ_REQUIRE_SEVEN_KEYS`) was removed 2026-11-13.
- Piper TTS warmup — caught and logged.
- **Learner observation forwarder** — caught and logged since 2026-10-02. It only
  forwards skill evidence to backend-service; chat has to keep working without it.
- **Duplex voice readiness** — caught and logged. `GET /voice/ready` runs the same
  check per request and answers 503, so raising at boot gated nothing that was not
  already gated while costing the whole process.
- **content_etl staleness watch** — caught and logged; its optional dependencies
  are not in every image, so the import itself can fail.

`test_main_lifespan.py::test_every_optional_subsystem_catches_its_own_failure`
fails if a fifth flag-gated subsystem arrives unguarded, and
`test_mongo_remains_the_one_fatal_dependency` stops the Mongo `raise` being
softened into a warning.

### ai-service memory — two budgets, one model

On 2026-12-11 `/recommendations` took 3.4 s on every cache miss while the log said
`Memory pressure (1404MB > 1400MB)` 158 times. `ModelGateway` compared **whole-process RSS** with
`MAX_MEMORY_MB`, a budget for *its own models*. After warm-up the process sits at ~1.15–1.25 GB of live
data (concept matrix, KG, GLiNER, torch), so the 1400 line was only 150–250 MB above the baseline; what
crossed it was a second copy of MiniLM (RSS 1374 while loaded, a 1404 plateau). The loop then evicted
that model 46 s after it was loaded (idle timeout 300 s) and the next request loaded it again.
Prometheus `process_resident_memory_bytes` is the series that shows this.

- **`MAX_MEMORY_MB` is the model budget**: the sum of `estimated_memory_mb` of loaded models. It
  gates loading and eviction. `process_limit_mb` is a separate guard (85% of the cgroup limit, or
  `PROCESS_MEMORY_LIMIT_MB`): over it, `_enforce_memory` first returns heap (`gc` + `malloc_trim`) and
  evicts idle models only if that is not enough. Both warn once per episode, not once per minute.
  The retrieval warm-up ends with `release_heap()` too; it returns ~150 MB (1.29 → 1.14 GB), the rest
  of that RSS is live data, not garbage.
- **One MiniLM per process.** `MiniLMHandler` takes the model from `get_shared_sentence_transformer`
  (the same `_SHARED_MODELS` entry `EmbeddingServiceV3` uses), so the gateway's `minilm` is registered
  with `estimated_memory_mb=0` and a reload is a dict lookup. Models with an estimate of 0 are never
  evicted for memory: it would change neither budget.
- **Candidate vectors are cached, queries are not** (`_vector_cache`, 4096 entries, ~6 MB). Encoding the
  ~200 catalog texts was the real cost of a miss. Measured on prod after the fix (internal `rank`, 200
  synthetic candidates): 1.47 s the first time after a restart, 0.04 s after that, RSS +33 MB instead of
  +230 MB. After a restart every concurrent request misses on the same catalog, so misses encode one at a
  time (`_vector_lock`): the others wait and find the vectors, instead of N encodes saturating the 2 vCPUs.
  A text over 2000 chars is encoded but never kept (the model reads 256 tokens; one huge description
  would otherwise pin memory in 4096 slots).

### Learner observation spool — what a failed delivery means

`SpoolForwarder` in `ai-service/api/services/learner_observation_spool.py` is
lease-based with exponential backoff; the part that was wrong was treating every
failure as "retry in a moment". Three outcomes now, and the distinction is the
whole point:

| Failure | Meaning | Outcome |
|---|---|---|
| 401 / 403 / 404 | The receiver is switched off (`LEARNER_STATE_ENABLED=false` 404s the whole route) or the shared token is wrong | Park for `RECEIVER_OFF_BACKOFF_SECONDS` (300) and **hand the attempt back** — the data is good and a week of downtime must not exhaust its budget |
| 400 / 422 | The payload was refused; the allowlist rejects an unknown key, so a replay cannot help | `dead` immediately |
| 5xx, 429, timeout, no status | Transient | Backoff, `dead` after `MAX_DELIVERY_ATTEMPTS` (10) |

- **Only `delivered_at` and `dead_at` carry a TTL.** Pending and retry rows
  deliberately never expire — they are evidence still waiting to ship. Before
  `dead_at` existed, a row that could never be delivered lived forever *and*
  retried every 30s, and with the receiver off that was every row.
- **Queue depth is emitted by the worker loop on a 60s timer**, not after a
  successful delivery: the backlog matters most when nothing is being delivered,
  which is exactly when the old gauge went stale. It reaches operators through
  `/api/v1/ai/monitoring/dashboard`, so no extra endpoint is needed.
- The feature needs **both** switches agreeing — `LEARNER_STATE_MODE` on
  ai-service and `LEARNER_STATE_ENABLED` on backend-service — plus a byte-identical
  `LEARNER_STATE_INTERNAL_TOKEN` and audience. A mismatch now shows up as the
  `learner_state_degraded_total.receiver_off` counter rather than a silent spin.

**Run the ai-service suite in slices.** The whole thing in one `pytest` gets
killed (SIGTERM, no output at all, which looks like a hang rather than a limit):
`tests/` minus the big dirs, then `tests/stt`, `tests/trace_cag`,
`tests/benchmark`, `tests/load`, `tests/content_etl` separately.

**`tests/test_main_lifespan.py` reads `ai-service/.env`.** `Settings` loads that
file, so a local `LEARNER_STATE_MODE` used to decide whether a lifespan test
passed. Pin any setting a startup branch keys off, rather than inheriting it from
whatever the machine has.
