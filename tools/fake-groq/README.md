# fake-groq

A stand-in for Groq's chat-completions API so load tests exercise ai-service (SSE, queues,
Piper, STT) without spending quota. Run it next to a staging stack and set, on that
stack's ai-service only: `GROQ_BASE_URL=http://fake-groq:9000/openai/v1` (internal hosts only;
see `ai-service/api/core/groq_endpoint.py`) and a dummy `GROQ_API_KEYS`.

| Env | Default | Meaning |
|---|---|---|
| `FAKE_GROQ_TTFT_MS_MIN` / `_MAX` | 300 / 800 | time to first token, uniform |
| `FAKE_GROQ_TOKENS_PER_SECOND` | 40 | streaming speed |
| `FAKE_GROQ_REPLY_TOKENS` | 60 | words in a reply |
| `FAKE_GROQ_RATE_429` / `_RATE_5XX` | 0 / 0 | fraction of requests answered with 429 / 503 |
| `FAKE_GROQ_JSON_REPLY` | `{}` | content for `response_format: json_object` calls |

Test: `cd tools/fake-groq && pytest test_app.py`.
