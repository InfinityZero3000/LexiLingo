<div align="center">

<img src="flutter-app/design-sources/logo/logo_1.png" alt="LexiLingo Logo" width="180" />

# LexiLingo

### The AI English Tutor That Actually Understands You

**TRACECAG · Real-Time Voice · Knowledge Graph · CEFR Assessment**

---

[![Flutter](https://img.shields.io/badge/Flutter-3.24+-02569B?style=for-the-badge&logo=flutter&logoColor=white)](https://flutter.dev)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.136+-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org)
[![LangGraph](https://img.shields.io/badge/LangGraph-1.2+-ff6b35?style=for-the-badge&logo=langchain&logoColor=white)](https://langchain-ai.github.io/langgraph/)
[![License](https://img.shields.io/badge/License-MIT-22c55e.svg?style=for-the-badge)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-iOS%20%7C%20Android%20%7C%20Web-8b5cf6?style=for-the-badge)](https://github.com/InfinityZero3000/LexiLingo)

<br/>

> *Most language apps give you the same lesson regardless of who you are.*
> *LexiLingo builds a live knowledge graph of your concept gaps, diagnoses errors in real time,*
> *and generates personalized explanations — not templates.*

<br/>

[**Quick Start**](#6-getting-started) · [**Architecture**](#2-architecture-overview) · [**API Overview**](#9-api--service-overview) · [**TRACECAG**](#10-ai--TRACECAG--knowledge-graph)

</div>

---

## 1. Project Overview

LexiLingo is a full-stack AI English tutoring platform built as a **monorepo with 5 deployable services**. It combines a Flutter mobile app, a FastAPI backend, a Python AI service, a React admin dashboard, and an MCP agent server.

### Target users

| User type | Description |
|-----------|-------------|
| **Learner** | English learner (A1–C2) using the mobile app for lessons, vocabulary, AI chat, voice practice |
| **Admin** | Content manager / super-admin using the dashboard to manage users, courses, and system config |
| **Developer / Agent** | IDE tool users and AI agents accessing the MCP server for localization and graph tooling |

### Core capabilities

- **Adaptive vocabulary** — FSRS review schedule per learner and word, with a delta-rule mastery estimate
- **Structured courses** — CEFR-tagged A1→C2 curriculum with units, lessons, and exercises
- **AI tutor (Lexi Chat)** — Contextual conversation powered by the TRACECAG pipeline
- **Topic-based chat** — Conversation practice across 68 topic catalogs (60 TraceCAG-generated, A1–C1, 16 categories)
- **Voice / pronunciation** — Whisper speech-to-text and Piper text-to-speech; read-aloud is checked by comparing the transcript with the target sentence
- **CEFR proficiency assessment** — Multi-skill diagnostic (grammar, vocabulary, fluency)
- **Gamification** — XP, leagues, achievements, shop, leaderboard, streaks
- **Knowledge graph** — Live KuzuDB graph of learner concept mastery, updated per interaction
- **Admin dashboard** — Full CMS for courses, vocabulary, users, analytics, and AI model config
- **Content feed** — Books, news articles (BBC Learning English), podcasts, YouTube clips

---

## 2. Architecture Overview

The system is organized into 8 architectural layers:

| Layer | Role | Primary tech |
|-------|------|-------------|
| **Flutter Mobile App** | Cross-platform learner UI (iOS / Android / Web) | Dart 3.8, Flutter 3.24, Provider, GetIt |
| **Backend API Service** | REST API, auth, data persistence, business logic | Python 3.13, FastAPI, SQLAlchemy 2 async, PostgreSQL, Redis |
| **AI Service** | LLM orchestration, knowledge graph, voice pipeline | Python 3.11, FastAPI, LangGraph, KuzuDB, Faster-Whisper, Piper |
| **Admin Dashboard** | Content management and monitoring SPA | TypeScript, React 18, Vite, Zustand, Recharts |
| **MCP Agent Server** | IDE integration tools via Model Context Protocol | Python, MCP SDK, stdio transport |
| **Infrastructure & Deployment** | Container orchestration, API gateway, observability | Docker Compose, nginx, PostgreSQL, Redis, MongoDB |
| **CI/CD Pipelines** | Automated test, build, deploy, i18n sync | GitHub Actions |
| **Documentation** | Architecture docs, feature plans, i18n guides | Markdown |

### System diagram

![LexiLingo System Architecture](docs/architecture_lexilingo.png)

### Why TRACECAG over RAG?

| | Traditional RAG | LexiLingo TRACECAG |
|-|----------------|--------------------|
| **Context source** | Static document chunks | Live KuzuDB knowledge graph + Redis learner cache |
| **Personalization** | None — same docs for everyone | Per-user mastery scores, error history, CEFR level |
| **Retrieval latency** | Vector search on every turn | Pre-cached learner profile + graph BFS |
| **Curriculum awareness** | Zero | Prerequisite chains: "Past Simple → Past Perfect → Reported Speech" |
| **Error diagnosis** | Not possible | Dedicated Diagnose node maps errors to KG concept IDs |

---

## 3. Key Features

| Feature | Description | Main layer |
|---------|-------------|-----------|
| TRACECAG AI Tutor | Responses grounded in learner's live knowledge graph via TraceCag pipeline | AI Service |
| CEFR Assessment | Server-graded placement and level exam; the overall score weighs four skills 20% each, vocabulary and grammar 10% each | Backend |
| Spaced Repetition | FSRS schedule plus delta-rule mastery (`delta-fsrs`), see `docs/LEARNER_MODEL_GLOSSARY.md` | Backend |
| Voice Pronunciation | WebSocket STT (Whisper), TTS (Piper) and transcript-based pronunciation check | AI Service |
| Structured Curriculum | CEFR A1–C2 courses, units, lessons with XP rewards | Backend + Mobile |
| Gamification | XP, level-up, leagues, weekly challenges, achievements, in-app shop | Backend + Mobile |
| Topic Chat | AI conversations on 68 topic catalogs — 60 TraceCAG-generated scenarios (A1–C1, 16 real-world categories) | AI Service |
| Content Feed | Books, BBC Learning English articles, podcasts, YouTube clips | Backend + Mobile |
| Admin CMS | Full CRUD for courses, vocabulary, users + analytics and AI model config | Admin Dashboard |
| MCP IDE Tools | i18n key manager and schema lookups for developer workflow | MCP Server |
| Multi-language UI | 7 locales: English, Vietnamese, Japanese, Korean, Chinese, French, Spanish | Mobile |
| Offline Support | sqflite local cache for vocabulary and progress | Mobile |

---

## 4. Tech Stack

| Area | Technology |
|------|-----------|
| **Mobile** | Flutter 3.24+, Dart 3.8, Provider, GetIt, sqflite, Dio/http |
| **Frontend (Admin)** | React 18, TypeScript 6, Vite, Zustand 5, Recharts, TanStack Query 5 |
| **Backend** | Python 3.13, FastAPI 0.136+, SQLAlchemy 2 async, Alembic, Pydantic v2 |
| **AI Orchestration** | LangGraph 1.2+, LangChain Core |
| **LLM** | Groq (primary); Gemini as a fallback when `GEMINI_API_KEY` is set |
| **LLM (Local)** | Optional, development only: Ollama (`OLLAMA_ENABLED`), llama.cpp (`requirements-local-llm.txt`) |
| **Voice STT** | Faster-Whisper (base–small, int8, CUDA) |
| **Voice TTS** | Piper TTS (en_US-lessac-medium.onnx) |
| **Knowledge Graph** | KuzuDB 0.11+ (embedded graph DB) |
| **Vector Embeddings** | all-MiniLM-L6-v2 (ONNX Runtime) |
| **Primary DB** | PostgreSQL 14+ (asyncpg) |
| **Cache / Sessions** | Redis 7 |
| **AI Logs / History** | MongoDB (Motor async driver) |
| **Auth** | JWT (PyJWT), Firebase Admin SDK, Google OAuth 2.0 |
| **API Gateway** | nginx (TLS, rate limiting, routing) |
| **Container** | Docker Compose (production multi-service stack) |
| **CI/CD** | GitHub Actions (ci.yml, cd.yml, crowdin-sync.yml) |
| **i18n** | Crowdin (synced via GitHub Action) |
| **MCP** | Model Context Protocol Python SDK (stdio transport) |

---


## 5. Getting Started

### Prerequisites

| Tool | Version |
|------|---------|
| Python | 3.11+ |
| Flutter | 3.24+ |
| Node.js | 18+ (for admin dashboard) |
| PostgreSQL | 14+ |
| Redis | 7+ |
| Docker & Docker Compose | Latest (optional but recommended) |

### Option A — Docker (recommended)

```bash
git clone https://github.com/InfinityZero3000/LexiLingo.git
cd LexiLingo

# Copy and fill environment variables
cp .env.example .env # root-level env for compose
cp backend-service/.env.example backend-service/.env
cp ai-service/.env.example ai-service/.env

# Start all services (postgres, redis, mongodb, backend, ai-service)
docker-compose up -d
```

### Option B — All services locally (no Docker)

```bash
bash scripts/start-all.sh
```

This script starts the backend, AI service, and Flutter web in the background, writing logs to `logs/`.

### Manual setup per service

#### Backend API

```bash
cd backend-service
python -m venv venv && source venv/bin/activate
pip install -c requirements.lock -r requirements-dev.txt
cp .env.example .env # fill DATABASE_URL, SECRET_KEY, etc.

createdb lexilingo
alembic upgrade head # run DB migrations

uvicorn app.main:app --reload --port 8000
```

#### AI Service

```bash
cd ai-service
bash setup.sh # creates venv, installs deps, copies .env
source venv/bin/activate
# fill .env: Groq keys, GEMINI_API_KEY (fallback), KUZU_DB_PATH, REDIS_URL, etc.
uvicorn api.main:app --reload --port 8001
```

#### Flutter Mobile App

```bash
cd flutter-app
flutter pub get
cp .env.example assets/env/.env # set API_BASE_URL

flutter run # default device
make run-web # Chrome
make run-ios # iOS simulator
make run-android # Android emulator/device
```

#### Admin Dashboard

```bash
cd admin-service
pnpm install
cp .env.example .env # set VITE_BACKEND_URL, VITE_AI_URL
pnpm dev # dev server at http://localhost:5173
```

---

## 6. Environment Variables

Copy `.env.example` in each service directory and fill in the required values.

| Service | Key variables |
|---------|--------------|
| `backend-service` | `DATABASE_URL`, `SECRET_KEY`, `REDIS_URL`, `ALLOWED_ORIGINS` |
| `ai-service` | Groq keys, `GEMINI_API_KEY` (fallback), `KUZU_DB_PATH`, `REDIS_URL`, `MONGODB_URI`, `BACKEND_SERVICE_URL` |
| `admin-service` | `VITE_BACKEND_URL`, `VITE_AI_URL` |

---

## 7. Scripts

```bash
# Start / stop all services locally
bash scripts/start-all.sh
bash scripts/stop-all.sh

# Docker
docker-compose up -d
docker-compose down

# Flutter (via Makefile)
make run-web       # Chrome
make run-ios       # iOS simulator
make build-apk     # Android release

# Backend
alembic upgrade head   # run migrations
pytest tests/          # run tests
```

---

## 8. API Overview

Production API requests route through **nginx** (`:80`/`:443`). Interactive OpenAPI docs are available locally at `http://localhost:8000/docs` (backend) and `http://localhost:8001/docs` (AI service).

**Backend `/api/v1/`** — auth, users, courses, vocabulary, learning, progress, gamification, challenges, games, proficiency, admin, analytics, monitoring, content feeds (books/news/podcasts/youtube)

**AI Service `/api/v1/`** — lexi chat (TraceCag), topic chat, STT/pronunciation, TTS, WebSocket dual-stream (`/ws/stream`), AI analytics, admin config

---

## 9. TRACECAG / Knowledge Graph

The AI tutor uses a **LangGraph StateGraph** (`ai-service/api/services/trace_cag/`) with 4 nodes: **Diagnose → Retrieve → Ground → Generate**. Each response is grounded in the learner's live KuzuDB concept graph rather than static documents. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for a detailed pipeline diagram.

### TRACE-CAG Architecture

![TRACE-CAG Architecture](docs/tracecag.png)

TRACE-CAG runs as a **hierarchical, memory-first pipeline** with three reuse tiers:

| Tier | Mechanism | When triggered |
|------|-----------|----------------|
| **L0 Exact Reuse** | Normalized query + level key lookup | Identical query seen before |
| **L1 Concept-State Reuse** | Bucket lookup → PCC filter → candidate ranking | Near-hit on concept fingerprint |
| **L2 Grounded Reconstruction** | KG expand → retrieve evidence → diagnose → generate | Cache miss or unsafe reuse |

Online routing extracts 5 features per query — Intent, Level, Seed Concepts, Neighborhood, Profile State — and passes them through the **TRACE Gate / PCC Gate** for admissibility checks (intent match, concept scope, level compatibility, freshness, profile epoch) before selecting the reuse tier.

Key locations:
- Runtime graph DB: `ai-service/data/kuzu_db/`
- Seed concepts: `ai-service/data/kg/*.json` (incl. `06_tracecag_topic_expansion.json` — 4,040 nodes)
- KG synthesis: `ai-service/scripts/build_kg.py --force`
- Pipeline source: `ai-service/api/services/trace_cag/`
- Codebase architecture graph: `.understand-anything/knowledge-graph.json`

---

## 10. Contributing

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

---

## 11. License

MIT License — see [LICENSE](LICENSE).

```
Copyright (c) 2026 Nguyen Thang
```

---

<div align="center">

[Architecture Docs](docs/ARCHITECTURE.md) · [Report Issue](https://github.com/InfinityZero3000/LexiLingo/issues) · [Discussions](https://github.com/InfinityZero3000/LexiLingo/discussions)

Built by [InfinityZero3000](https://github.com/InfinityZero3000)

</div>
