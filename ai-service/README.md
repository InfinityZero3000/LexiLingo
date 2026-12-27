# AI Service

> AI chat, text analysis, and learning analytics service.

[![FastAPI](https://img.shields.io/badge/FastAPI-0.109-009688?logo=fastapi)](https://fastapi.tiangolo.com/)
[![MongoDB](https://img.shields.io/badge/MongoDB-7.0-47A248?logo=mongodb)](https://www.mongodb.com/)

---

## Features

### 🤖 AI Chat (Gemini)
- Context-aware conversations với AI tutor
- Session management với message history
- Language learning focused responses
- Multi-language support

### 📝 Text Analysis
- Grammar checking & correction
- Vocabulary extraction
- Fluency scoring
- Error pattern detection

### 📊 Learning Analytics
- User learning patterns
- Common error analysis
- Progress recommendations
- Interaction statistics

### 💬 Chat Management
- Session creation & retrieval
- Message history
- Conversation context

## TRACE-CAG Benchmark

The canonical benchmark calls the production
`api.services.trace_cag.TraceCAGPipeline`; the old standalone simulator is not
part of the current daily flow. Runbook and protocol details are in
[`model-development/benchmark/README.md`](model-development/benchmark/README.md).

```bash
venv/bin/python model-development/benchmark/benchmark.py drift-safety \
  --mode tracecag_full --n-clusters 5 \
  --provider groq --model qwen/qwen3.8-27b

venv/bin/python model-development/benchmark/run_daily_benchmark.py --day 5
```

The migrated 240-variant dataset remains exploratory until its pending review
and placeholder-answer quality issues are resolved.

---

## API Endpoints

```
/api/v1
├── /chat
│   ├── POST /sessions             — Create chat session
│   ├── POST /messages             — Send message, get AI response
│   ├── GET /sessions/{id}/messages — Get session history
│   └── GET /sessions/user/{id}    — User's sessions
│
├── /ai
│   ├── POST /interactions         — Log AI interaction
│   ├── GET /interactions/user/{id} — User's history
│   ├── POST /{id}/feedback        — Submit feedback
│   └── GET /analytics/user/{id}/errors — Error analytics
│
├── /users
│   ├── GET /{id}/learning-pattern — Learning patterns
│   └── GET /{id}/stats            — AI interaction stats
│
└── /health                        — Service health
```

---

## Tech Stack

| Component | Technology |
|-----------|------------|
| Framework | FastAPI |
| Database | MongoDB |
| AI | Google Gemini API |
| Async Driver | Motor |

---

## Project Structure

```
ai-service/
├── api/
│   ├── core/              # Config, database
│   ├── models/            # Pydantic schemas
│   ├── routes/            # API endpoints
│   ├── services/          # Business logic
│   │   └── qwen_engine.py # AI engine
│   └── main.py
├── config/                # MongoDB config
├── scripts/               # DB initialization
├── requirements.txt       # runtime, what the images install
├── requirements-dev.txt   # tests, lint, plotting (CI and local)
└── Dockerfile
```

### Embedding model

MiniLM runs on ONNX Runtime. The images download the pinned model at build time; locally run it once
(without it, development falls back to hash embeddings, which have no semantic meaning):

```bash
python scripts/download_minilm.py
```

A change of runtime or weights is checked with `scripts/compare_embeddings.py`.

---

## Data Models

### Chat Session
```json
{
  "session_id": "uuid",
  "user_id": "string",
  "title": "Conversation Title",
  "created_at": "2024-01-01T00:00:00Z",
  "message_count": 10
}
```

### AI Interaction
```json
{
  "user_id": "string",
  "session_id": "uuid",
  "interaction_type": "chat|grammar_check|vocabulary",
  "input_text": "User input",
  "ai_response": { ... },
  "feedback": { "rating": 5 }
}
```

### Learning Pattern
```json
{
  "user_id": "string",
  "common_errors": ["article", "tense"],
  "strengths": ["vocabulary", "pronunciation"],
  "recommendations": ["Focus on grammar"],
  "stats": { "total_interactions": 150 }
}
```

---

## Configuration

Required environment variables:

| Variable | Description |
|----------|-------------|
| `MONGODB_URI` | MongoDB connection string |
| `GEMINI_API_KEY` | Google Gemini API key |

Optional:
- `MONGODB_DATABASE` — Database name (default: lexilingo_dev)
- `ALLOWED_ORIGINS` — CORS origins
- `RATE_LIMIT_PER_MINUTE` — API rate limiting

---

## Related Services

- **Backend Service** — User & course data at port 8000
- **Flutter App** — Mobile/Web frontend

## Production E2E

Use [docs/production-e2e-runbook.md](docs/production-e2e-runbook.md) for the pinned deploy, seven-key Groq preflight, real-provider smoke/latency report, and rollback procedure.

---

## License

MIT License
