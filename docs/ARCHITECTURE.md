# LexiLingo — Architecture Overview

> **Version**: 2.0 | **Updated**: 2026-06-01
> Generated from knowledge graph: 1,844 nodes · 2,174 edges · 1,133 source files

---

## 1. Tổng quan hệ thống

LexiLingo là ứng dụng học tiếng Anh AI-first với kiến trúc **monorepo 5 service**, kết hợp:

- **TRACECAG** — Graph-Context Augmented Generation: ground câu trả lời AI vào live knowledge graph của người học (thay vì RAG trên static documents)
- **TraceCag Pipeline** — LangGraph StateGraph: Diagnose → Retrieve → Ground → Generate
- **CEFR Adaptive Curriculum** — Nội dung tự điều chỉnh A1→C2
- **Real-time Voice** — Dual-stream STT/TTS đồng thời qua WebSocket
- **Spaced Repetition** — SuperMemo SM-2 / FSRS cho vocabulary

---

## 2. Sơ đồ kiến trúc hệ thống

```mermaid
graph TB
 subgraph CLIENT[" Client Layer"]
 MOBILE["Flutter Mobile App<br/>(iOS · Android · Web)<br/>Dart 3 · Provider · Clean Arch"]
 ADMINUI["React Admin Dashboard<br/>(SPA)<br/>TypeScript · Vite · Zustand"]
 IDE["IDE / Claude Code<br/>(MCP Client)"]
 end

 subgraph GATEWAY[" Gateway Layer"]
 NGINX["nginx API Gateway<br/>Port 80/443<br/>TLS · Rate Limiting · Routing"]
 end

 subgraph BACKEND[" Backend API Service<br/>FastAPI · Python 3.11 · Port 8000"]
 B_AUTH["Auth<br/>(JWT + Firebase)"]
 B_LEARN["Learning<br/>(Courses · Progress)"]
 B_VOCAB["Vocabulary<br/>(SM-2 FSRS)"]
 B_GAME["Gamification<br/>(XP · League · Shop)"]
 B_CONTENT["Content<br/>(Books · News · Podcast · YouTube)"]
 B_ADMIN["Admin & Analytics<br/>(RBAC · Monitoring)"]
 end

 subgraph AI[" AI Service<br/>FastAPI · Python 3.11 · Port 8080"]
 direction TB
 TRACECAG["TraceCag Pipeline<br/>(LangGraph StateGraph)<br/>Diagnose → Retrieve → Ground → Generate"]
 KG["Knowledge Graph Engine<br/>KuzuDB + TF-IDF<br/>CEFR-weighted BFS"]
 VOICE["Voice Pipeline<br/>Whisper STT · Piper TTS<br/>HuBERT Phoneme Analysis"]
 MODELS["Model Gateway<br/>Qwen3-1.7B · LLaMA3-VI<br/>Gemini Flash (fallback)"]
 EMBED["Embeddings<br/>all-MiniLM-L6-v2<br/>Vector Store"]
 end

 subgraph MCP[" MCP Agent Server<br/>Port 8001 · stdio transport"]
 MCP_I18N["i18n Manager<br/>(7 languages)"]
 MCP_MODELS["Model Handlers<br/>Whisper · HuBERT · Piper<br/>Qwen · Gemini"]
 end

 subgraph DATA[" Data Layer"]
 POSTGRES["PostgreSQL<br/>(Primary DB)"]
 REDIS["Redis<br/>(Cache · Sessions · Subgraph)"]
 MONGO["MongoDB<br/>(Logs · Chat History)"]
 KUZU["KuzuDB<br/>(Knowledge Graph)"]
 end

 subgraph INFRA[" Infrastructure"]
 CICD["GitHub Actions<br/>(CI · CD · Crowdin)"]
 DOCKER["Docker Compose<br/>(Production)"]
 end

 %% Client → Gateway
 MOBILE -->|"HTTPS REST / WebSocket"| NGINX
 ADMINUI -->|"HTTPS REST"| NGINX
 IDE -->|"stdio MCP"| MCP

 %% Gateway → Services
 NGINX -->|"/api/v1/*"| BACKEND
 NGINX -->|"/ai/* /chat/*"| AI

 %% Backend → Data
 BACKEND --> POSTGRES
 BACKEND --> REDIS
 BACKEND -->|"AI proxy calls"| AI

 %% AI → Data
 AI --> REDIS
 AI --> MONGO
 AI --> KUZU
 AI --> EMBED

 %% AI internals
 TRACECAG --> KG
 TRACECAG --> VOICE
 TRACECAG --> MODELS
 KG --> KUZU
 VOICE --> MODELS

 %% MCP → AI
 MCP_MODELS -->|"local model calls"| MODELS

 %% Infra
 CICD --> DOCKER
 DOCKER -.->|"deploys"| BACKEND
 DOCKER -.->|"deploys"| AI
 DOCKER -.->|"deploys"| ADMINUI

 classDef service fill:#2563eb,color:#fff,stroke:#1d4ed8
 classDef data fill:#059669,color:#fff,stroke:#047857
 classDef client fill:#7c3aed,color:#fff,stroke:#6d28d9
 classDef gateway fill:#d97706,color:#fff,stroke:#b45309
 classDef infra fill:#64748b,color:#fff,stroke:#475569

 class BACKEND,AI,MCP service
 class POSTGRES,REDIS,MONGO,KUZU data
 class MOBILE,ADMINUI,IDE client
 class NGINX gateway
 class CICD,DOCKER infra
```

---

## 3. Module chi tiết

### 3.1 Flutter Mobile App

| Thuộc tính | Chi tiết |
|---|---|
| **Platform** | iOS · Android · Web (Flutter 3.24+) |
| **State Management** | Provider + GetIt (DI) |
| **Architecture** | Clean Architecture — features/[domain]/{data,domain,presentation} |
| **Offline** | sqflite local cache |
| **i18n** | 7 ngôn ngữ (en, vi, zh, ja, ko, es, fr) |

**Feature modules (21 modules):**

```
flutter-app/lib/features/
├── auth/ — Đăng nhập, Google Sign-In, Firebase Auth
├── learning/ — Lộ trình học Duolingo-style (zigzag roadmap, bezier path)
├── vocabulary/ — Thẻ từ vựng + SM-2/FSRS spaced repetition
├── lexi_chat/ — Chat AI với TraceCag (streaming)
├── chat/ — Topic-based conversations
├── voice/ — Luyện phát âm (HuBERT phoneme feedback)
├── course/ — Danh mục khoá học CEFR A1→C2
├── progress/ — Thống kê học tập, streak, heatmap
├── gamification/ — XP, achievements, league, shop, leaderboard
├── games/ — Mini-games từ vựng
├── achievements/ — Badge system
├── level/ — CEFR level tracking
├── social/ — Friend system
├── profile/ — User profile & settings
├── books/ — Graded readers
├── news/ — BBC/CNN learning articles
├── podcast/ — English podcasts
├── youtube/ — YouTube learning content
├── home/ — Dashboard chính
├── notifications/ — Push notifications (FCM)
└── user/ — Account management
```

**Luồng dữ liệu:**
```
UI Widget → Provider (ChangeNotifier) → UseCase → Repository
→ RemoteDataSource (HTTP/WS) → nginx Gateway → Backend/AI
→ LocalDataSource (sqflite) ← cache
```

---

### 3.2 Backend API Service

| Thuộc tính | Chi tiết |
|---|---|
| **Framework** | FastAPI + Uvicorn |
| **ORM** | SQLAlchemy 2.0 async |
| **DB** | PostgreSQL (primary), Redis (cache/sessions) |
| **Auth** | JWT (RS256) + Firebase Admin SDK |
| **Migrations** | Alembic |
| **Port** | 8000 (internal), exposed qua nginx |

**24 route groups:**

```
/api/v1/
├── auth/ — Register, login, refresh, Firebase exchange, OAuth
├── users/ — Profile CRUD, avatar, preferences
├── courses/ — Course/unit/lesson catalog (CEFR-tagged)
├── categories/ — Course categories
├── vocabulary/ — Word bank, SM-2 review scheduling
├── learning/ — Session tracking, lesson completion
├── progress/ — Streak, XP, enrollment, roadmap
├── gamification/ — Achievements, wallet, leaderboard, shop, social
├── challenges/ — Weekly challenges
├── games/ — Game sessions (word guess, flash cards...)
├── xp/ — XP transactions, level-up
├── proficiency/ — CEFR multi-skill assessment
├── admin/ — Content management (CRUD courses/vocab/grammar)
├── user-management/ — Admin: bulk user ops, ban, reset
├── rbac/ — Role & permission management
├── analytics/ — DAU/MAU, retention, engagement metrics
├── monitoring/ — Service health, AI model status
├── books/ — Graded reader catalog
├── news/ — Article feed (BBC Learning English)
├── podcasts/ — Podcast episodes
├── youtube/ — YouTube clip metadata
├── ai-audit/ — AI request/response logging
├── devices/ — Device registration (push notifications)
└── health/ — Liveness/readiness probe
```

**Core infrastructure:**
```
app/core/
├── config.py — Settings singleton (Pydantic BaseSettings, .env)
├── database.py — Async SQLAlchemy engine + session factory
├── security.py — bcrypt hash, JWT create/decode, Google OAuth verify
├── firebase_auth.py— Firebase Admin token verification
├── dependencies.py — FastAPI Depends factories (auth guards, RBAC)
├── middleware.py — PNA → CORS → RateLimit → RequestID → Logging
├── redis.py — Redis singleton
└── cache.py — Redis/memory dual-layer cache
```

---

### 3.3 AI Service

| Thuộc tính | Chi tiết |
|---|---|
| **Framework** | FastAPI + Uvicorn |
| **AI Orchestration** | LangGraph (StateGraph) |
| **Graph DB** | KuzuDB (knowledge graph) |
| **Vector Search** | FAISS / sentence-transformers |
| **Voice STT** | Faster-Whisper v3 (small, 244MB) |
| **Voice TTS** | Piper (en_US-lessac-medium) |
| **Pronunciation** | HuBERT-large-ls960-ft (Facebook) |
| **LLM** | Qwen3-1.7B (primary) → Gemini Flash (fallback) |
| **Vietnamese** | LLaMA3-VI 3B (lazy-loaded) |
| **Port** | 8080 (internal) |

**TraceCag Pipeline (trái tim của TRACECAG):**

```
User Input
 │
 ▼
┌─────────────────────────────────────────────────────┐
│ TraceCag LangGraph StateGraph │
│ │
│ ┌──────────┐ ┌──────────┐ ┌──────────────────┐ │
│ │ DIAGNOSE │──▶│ RETRIEVE │──▶│ GROUND │ │
│ │ │ │ │ │ │ │
│ │ Error │ │ KG BFS │ │ Merge KG context │ │
│ │ classify │ │ +Vector │ │ + learner profile│ │
│ │ CEFR map │ │ +Redis │ │ into prompt │ │
│ └──────────┘ └──────────┘ └──────────────────┘ │
│ │ │
│ ┌─────────▼──────────┐ │
│ │ GENERATE │ │
│ │ Qwen2.5 / Gemini │ │
│ │ Streaming SSE │ │
│ └────────────────────┘ │
└─────────────────────────────────────────────────────┘
 │
 ▼
Response grounded in learner's personal knowledge graph
```

**Knowledge Graph (KuzuDB):**
```
KuzuDB schema:
 Nodes: Concept (CEFR level, mastery score, error history)
 Edges: prerequisite_of, related_to, confused_with

Retrieval pipeline:
 1. TF-IDF inverted index → seed concept candidates
 2. CEFR-weighted BFS → expand prerequisite graph
 3. Redis L0 subgraph hot-cache → sub-10ms hits
 4. all-MiniLM-L6-v2 embeddings → semantic re-rank
```

**Voice Pipeline:**
```
Speaking Practice:
 Microphone → WebSocket → dual_stream_orchestrator
 ├── STT: Faster-Whisper → transcript
 ├── TTS: Piper → audio response
 └── Pronunciation: HuBERT → phoneme analysis
 → Vietnamese error patterns (e.g. /θ/, /ð/, tones)
 → IPA comparison + feedback score
```

**Route groups:**
```
/api/v1/
├── chat/ — General conversation (TraceCag powered)
├── lexi/ — Lexi AI tutor (full session management)
├── stt/ — Speech-to-text + pronunciation scoring
├── tts/ — Text-to-speech synthesis
├── topics/ — Topic-based conversation catalog
├── ai/ — AI analytics, model health
├── admin/ — AI model management
└── /ws/stream — WebSocket dual-stream endpoint
```

---

### 3.4 React Admin Dashboard

| Thuộc tính | Chi tiết |
|---|---|
| **Framework** | React 18 + TypeScript + Vite |
| **State** | Zustand |
| **Charts** | Recharts |
| **Auth** | JWT (same Backend API) + RBAC roles |
| **Deploy** | Vercel |
| **i18n** | Vietnamese + English |

**Pages (18 pages):**

```
admin-service/src/pages/
├── LoginPage — Auth với backend JWT
├── AdminDashboard — Overview widgets
├── EnhancedAdminDashboard — Super admin view
├── SuperAdminDashboard — Cross-service metrics
├── UserManagementPage — User list, filter, ban, reset
├── CoursesPage — Course CRUD + import modal
├── UnitsPage / LessonsPage— Curriculum management
├── VocabularyPage — Word bank management
├── AchievementsPage — Badge/achievement management
├── ShopPage — In-app shop items
├── MonitoringPage — Service health, AI model status
├── AiModelsPage — LLM model configuration
├── ContentAnalyticsPage — Content engagement metrics
├── ContentLabPage — AI content generation
├── DatabasePage — DB health, query stats
├── LogsPage — System logs viewer
├── SystemSettingsPage — Global config (rate limits, flags)
└── AdminManagementPage — Sub-admin role assignment
```

---

### 3.5 MCP Agent Server

| Thuộc tính | Chi tiết |
|---|---|
| **Protocol** | Model Context Protocol (MCP) 1.0 |
| **Transport** | stdio (IDE integration) |
| **Port** | 8001 (HTTP mode) |
| **Use case** | AI agent tools cho developers / Claude Code |

**Available tools:**

```
MCP Tools:
├── manage_i18n_key — Thêm/cập nhật localization key trong 7 file JSON
├── whisper_handler — Chạy Whisper STT locally
├── hubert_handler — Phoneme analysis locally
├── piper_handler — TTS synthesis locally
├── qwen_handler — Qwen2.5 inference locally (4-bit quantized)
├── gemini_handler — Gemini API calls
└── ollama_qwen_handler— Ollama-served Qwen inference
```

**Use cases:**
- Developer gọi `manage_i18n_key` để sync localization keys qua Claude Code
- AI agent kiểm tra phát âm / sinh lời thoại trong IDE
- Automated content generation pipeline

---

## 4. Data flow chính

### 4.1 Học từ vựng (Spaced Repetition)

```
[Mobile] User reviews word
 │
 ▼
[nginx] → [Backend /api/v1/vocabulary/review]
 │
 ▼
[Backend] Calculate SM-2 interval
 │ UPDATE vocabulary_item (next_review, ease_factor, interval)
 ▼
[PostgreSQL] Persist review result
 │
 ▼
[Backend] Return next word in queue → [Mobile] Show next card
```

### 4.2 AI Chat với TRACECAG

```
[Mobile] User sends message
 │
 ▼
[nginx] → [AI Service /api/v1/lexi/chat (WebSocket SSE)]
 │
 ▼
[TraceCag Pipeline]
 ├── Diagnose: classify error type, map to CEFR concept
 ├── Retrieve: KuzuDB BFS + Redis L0 cache + vector search
 ├── Ground: inject KG context + learner mastery into prompt
 └── Generate: Qwen2.5 streaming → SSE → WebSocket → Mobile
 │
 ▼
[AI Service] Log session to MongoDB
[AI Service] Update KG mastery scores → KuzuDB
```

### 4.3 Speaking Practice

```
[Mobile] User speaks → audio chunks via WebSocket
 │
 ▼
[AI Service /ws/stream — dual_stream_orchestrator]
 ├── Whisper STT: audio → transcript (real-time)
 ├── HuBERT: audio → phoneme sequence → error detection
 │ └── Vietnamese patterns: /θ/→/t/, /ð/→/d/, tone mapping
 └── Piper TTS: response text → audio (streamed back)
 │
 ▼
[Mobile] Shows transcript + phoneme heatmap + IPA correction
```

---

## 5. Infrastructure & Deployment

```
Production Stack (docker-compose.production.yml):
┌─────────────────────────────────────────────────┐
│ nginx Gateway :80/:443 │
│ │ │
│ ├── backend-service (FastAPI) │
│ │ └── PostgreSQL (primary DB) │
│ │ └── Redis (cache/sessions) │
│ │ │
│ └── ai-service (FastAPI) │
│ └── MongoDB (logs/history) │
│ └── KuzuDB (knowledge graph) │
│ └── Redis (subgraph cache) │
│ │
│ Admin Dashboard (Vercel) │
│ Flutter Web (Vercel) │
└─────────────────────────────────────────────────┘

CI/CD (.github/workflows/):
├── ci.yml — Test on every PR (pytest + flutter test)
├── cd.yml — Deploy on merge to main
├── crowdin-sync.yml — Sync i18n strings với Crowdin
├── pr-agent.yml — AI code review on PRs
└── dependabot-auto-merge.yml — Auto-merge dependency updates
```

---

## 6. Dependency matrix

| | Mobile | Backend | AI Service | Admin | MCP |
|---|:---:|:---:|:---:|:---:|:---:|
| **nginx Gateway** | ← | ← | ← | ← | — |
| **PostgreSQL** | — | Y | — | — | — |
| **Redis** | — | Y | Y | — | Y |
| **MongoDB** | — | — | Y | — | Y |
| **KuzuDB** | — | — | Y | — | Y |
| **Firebase** | Y | Y | — | — | — |
| **AI Service** | via nginx | proxy | — | via nginx | direct |

---

## 7. Key technical decisions

| Decision | Rationale |
|---|---|
| **TRACECAG over RAG** | RAG retrieves from static docs; TRACECAG grounds on live learner mastery state — personalized per user per session |
| **KuzuDB for knowledge graph** | Embedded graph DB (no separate server), optimized for BFS traversal, CEFR prerequisite chains |
| **LangGraph StateGraph** | Explicit node routing (Diagnose→Retrieve→Ground→Generate) với conditional edges cho error recovery |
| **Dual-stream WebSocket** | STT và TTS chạy song song — giảm perceived latency xuống < 500ms cho speaking practice |
| **SM-2 / FSRS spaced repetition** | Proven algorithm với EF per-user — vocabulary retention tối ưu hoá theo từng người |
| **Provider (không Riverpod/Bloc)** | Simpler learning curve cho contributor, đủ mạnh cho scale hiện tại |
| **Monorepo** | 5 services trong 1 repo — dễ atomic commits, shared CI/CD, cross-service refactor |
| **nginx Gateway** | TLS, định tuyến và giới hạn lưu lượng tại gateway. Dịch vụ đích xác thực yêu cầu. |
| **MCP Server** | AI agents (Claude Code) có thể gọi trực tiếp voice models và i18n tools trong IDE |
# Scalable TRACE-CAG learner state

TRACE-CAG separates shared knowledge topology from sparse per-user state. KuzuDB stores user-agnostic concept traversal; PostgreSQL `learner_concept_states` is the learner-state source of truth. Personalized cache entries use an HMAC user scope and the scalar `learner_state_profiles.state_epoch`; shared subgraph cache entries never contain mastery or raw user identifiers.

Observation flow is durable and asynchronous: chat bulk-upserts deterministic events into MongoDB `learner_observation_spool` before the non-streaming response or terminal SSE marker, a lease worker forwards them to the backend, PostgreSQL commits idempotent outbox rows before ACK, and concurrent workers apply events with `FOR UPDATE SKIP LOCKED`. State, epoch and applied status change in one transaction.

Initial online limits are 60 concept candidates per request, 100 observations per backend batch, a 40 ms absolute learner-read deadline, and a 5,000-row cleanup batch. These are safety bounds, not measured capacity claims. Production p95/p99, safe concurrency, connection usage, cache hit rate and loss/divergence results must be recorded in `docs/operations/learner-state-rollout.md` after staged load tests; promotion is prohibited while those fields remain unmeasured.

## Flutter rules and the incidents behind them (from CLAUDE.md)

_Moved verbatim from `CLAUDE.md` on 2026-12-24: CLAUDE.md keeps the rule, this keeps the reason. Bracketed numbers are line ranges of `CLAUDE.md` at commit `c7bb6abf`._

[1068-1156]

### Flutter shared UI modules and the admin mobile app

Reuse these from `flutter-app/lib/core/` before writing a screen's own: `showConfirm`
(bottom-sheet confirm, `requireText` for type-to-confirm), `ViewStateBody` (skeleton /
empty / error-with-retry / data), `PaginatedListController` + `PaginatedListView` with a
`PageFetcher` (`page/page_size`, `page/per_page` or `limit/offset`), `DebouncedSearchField`,
`FilterChipBar` / `SegmentedTabs`, `StatCard`, `StatusPill`, `AppTextField`, and
`unwrapEnvelope` / `extractPage` (the backend mixes `{data}`, `{success,data}` and bare
bodies). Tokens: `AppSpacing`, `AppRadius`, `kMinTapTarget`, `context.status`, `AppTextRoles`.

The admin mobile app (`features/admin`) is built on them plus `AdminPermissions`
(permissions from `/admin/rbac/me/permissions`; it hides UI only, the backend enforces),
`AdminPalette` (`context.ac`, follows light and dark) and the `Admin*` widgets in
`features/admin/shared/`. **By design it has no delete, bulk, file-upload or money
actions** (permanent delete, role changes, wallet adjust, premium grant, gem limits,
partner keys, bulk import); those rows link to the web admin. It is no longer frozen:
new admin screens go here when they fit that rule, otherwise to `admin-service`.

**There is no admin login on mobile.** The panel opens from the profile of a signed-in
learner whose role is admin, and borrows that session: `LearnerSessionStore` reads the
learner tokens and renews them through the shared `refreshBackendToken` (refresh tokens
are single-use, so a second session would race the learner app for them). `AuthProvider`
only checks `/users/me` for an admin role; no session closes the panel, a non-admin sees
`/no-access`, a failed check offers a retry. Exit leaves the panel; it never logs the
learner out.

Adding a widget with `Card(`, `BoxDecoration(` or `showModalBottomSheet(` under
`flutter-app/lib/` needs a line in `docs/ui/learner-tactile-style-inventory.json`, or
`learner_surface_inventory_test` fails. `locale_keys.g.dart` is hand-appended on `dev`;
regenerating it would drop keys still in use.

### Flutter — per-account state (nothing of A's may be visible to B)

On 2026-11-19 the same prod account showed 300 / 65 / 0 gems (the real balance was 0),
badges came and went, and a second account tried to delete the first one's Lexi session
(403). Cause: every root `ChangeNotifier` is an app-lifetime singleton and logout cleared
only tokens plus seven providers. The rules that now hold it:

- **One reset point: `UserSessionSync`** (`features/auth/presentation/user_session_sync.dart`).
  A new root provider that holds per-user data gets a `reset()` and is added there; one
  that holds none is added to the allowlist **with a reason** in
  `test/features/auth/user_session_sync_guard_test.dart`, which fails otherwise. Register
  it through `UserSessionSync.provider<T>()` — a reset must not construct a provider the
  learner never opened. Stateful GetIt singletons (`KnownWordsService`,
  `ListeningHistoryRecorder`, `PodcastAudioHandler`) are not providers, so the guard cannot
  see them: add them to its hand-kept list and to `_resetServices`.
- **An account switch is a sign-out.** `AuthWrapper` can see the user id change with no
  signed-out frame in between (`SessionTracker`); it must run the same reset and the same
  `AccountDataCleaner` before `afterSignIn`.
- **Every async load that writes provider state checks `ResetEpoch`**
  (`core/state/reset_epoch.dart`) after each `await`. A response that lands after `reset()`
  belongs to the previous account and must be dropped, never re-queued — a retried flashcard
  review would be sent under the next account's token.
- **Storage: decide per key whether it is a cache or device-only data.** A cache of server
  data is deleted on logout (`AccountDataCleaner`; per-user `LocalCacheService` entries
  only, public offline caches stay). Device-only data (saved videos, podcast follows, book
  progress, notifications, recents) is keyed `UserScopeService.scopedKey(...)`, and legacy
  global values are claimed once by the first signed-in user (`setActiveUserId`) — never
  deleted outright, never shown to a second account.
- **Web has no persistent sync queue** (`BackgroundSyncQueueService` is off on web). Words
  added on web live in a per-user pending list until `/vocabulary/collection/quick-save`
  accepts them; a 400/409/422 drops the word, anything else keeps it. Never flush it under a
  different account's token.
- **A balance is never shown as 0 before it is known.** `GamificationProvider.wallet` is
  null until loaded: the pill shows "—" (tap to retry on failure), the shop refuses to
  decide "not enough gems" without it. The backend does not cache `/gamification/wallet` or
  `/achievements/me`: they were stale for up to 30 s after any write that forgot to
  invalidate, and `cache.py` once kept serving an in-memory copy after invalidation.
- **Badge images resolve in this order** (`resolveBadgeImage`): bundled asset by slug →
  `/media/...` via `ApiConfig.mediaBaseUrl` → absolute URL → placeholder. `achievements.badge_icon`
  must never point at a git branch that may not exist (`@feature` did, 44 of 48 rows); the
  backfill script and the admin page pin `@main`.

### Web tabs share storage; bundled assets are downloads

On 2026-11-26 a web learner was signed out by their own second tab, and the profile
page fetched ~18MB of badges.

- **Every read that decides a write uses `freshPreferences()`** (`core/storage/`).
  SharedPreferences caches per tab, so `getInstance()` there is stale. Queues of unsent
  data also re-read after each request and remove only what was sent — never write back
  a copy taken before an `await`. `test/guards/multi_tab_storage_guard_test.dart` lists
  the files that may skip this, each with its reason.
- **`refreshBackendToken` is the only caller of `/auth/refresh`** (guarded). Refresh
  tokens are single-use and reuse revokes the session. In admin web the one caller is
  `tryRefreshToken`; a session ends only on a 401/403 verdict (`endsSession`).
- **Size an image for where it is shown.** Badges are 384px quantized PNG; photos and
  banners are WebP. `test/guards/bundled_asset_size_test.dart` caps every bundled asset.
- **No endless decorative `repeat()` on a long-lived page**: each frame repaints it.


## Testing lessons (from CLAUDE.md)

_Moved verbatim from `CLAUDE.md` on 2026-12-24: CLAUDE.md keeps the rule, this keeps the reason. Bracketed numbers are line ranges of `CLAUDE.md` at commit `c7bb6abf`._

[1028-1058]

### Testing

- Backend: `pytest` from `backend-service/`
- Flutter: `flutter test` from `flutter-app/`
- **A package change is built before it merges.** The required "Flutter Analyze & Test" job
  runs `pub get --enforce-lockfile`, and on PRs `flutter build web --release` when
  `flutter-app/` changed and `flutter build apk --debug` when `pubspec.*` or `android/`
  changed. Unit tests run on the VM with mocks, so a broken web compile, plugin JS interop
  or Gradle/minSdk requirement used to surface only when CD built production. iOS is not
  built in CI.
- AI service integration tests: `pytest tests/trace_cag/`
- **The partner API reuses learner handlers with `current_user=None`.**
  `tests/test_integration_partner_routes.py` calls every database-backed partner path and
  needs a 200; a new partner path must be added there or to `EXTERNAL_ONLY` with a reason.
- **Flutter layers are guarded** (`test/guards/clean_architecture_layers_guard_test.dart`):
  `domain/` imports neither `data/` nor `presentation/` (nor Flutter widgets outside its
  allowlist), and `data/` does not import `presentation/`.
- Mocks must not be more permissive than the real callee: patch with
  `autospec=True`. A bare `AsyncMock` accepted a stale `httpx_module=` kwarg
  for months while `/api/v1/ai/translate` returned empty for every word.
- The same rule caught the ETL adapters from the other side: every fixture was
  hand-written to match what the adapter expected, so all three parsed 0 records
  from the real download while the suite stayed green. Shape a fixture like the
  artifact, not like the parser.
- **Two pytest runs cannot share one test database.** `conftest` does
  `DROP SCHEMA public CASCADE` + `create_all` per run, so a concurrent run tears
  the schema out from under the other; on 2026-08-17 that produced 21 failures
  and errors that all passed when re-run alone. Give each run its own database:
  `TEST_DATABASE_URL=postgresql+asyncpg://…/lexilingo_<name>_test pytest …`
  (the name must end in `_test` — conftest refuses otherwise and creates it if
  missing).
