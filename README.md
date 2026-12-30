# ObservIQ — AI Observability Platform

> Know what every LLM call in your application costs, how long it takes, and when it breaks.

Teams ship AI features and then lose track of them. Which model is handling
what, which feature is burning the budget, why p99 latency doubled last
Tuesday — the answers are scattered across provider dashboards or nowhere at
all. ObservIQ collects every call in one place.

Three pieces:

| | |
|---|---|
| [`observiq-sdk/`](observiq-sdk) | Python SDK — wraps your provider client, ships traces from a background thread |
| [`observiq-backend/`](observiq-backend) | FastAPI + Supabase — ingestion, multi-tenant API-key auth, analytics, LLM anomaly detection |
| [`observiq-dashboard/`](observiq-dashboard) | Next.js 14 — live traces, cost and latency breakdowns, anomalies |

**[Dashboard →](https://observ-iq.netlify.app)** · **[Documentation →](https://observiq-docs.netlify.app)**

---

## Quick start

### 1. Install the SDK

```bash
pip install observiq-sdk
```

### 2. Wrap your provider call

The SDK wraps the method your provider already gives you. The call site
doesn't change, and the response comes back untouched.

```python
from groq import Groq
from observiq_sdk import ObservIQ

groq = Groq(api_key="gsk_...")
oiq = ObservIQ(api_key="oiq_...", base_url="https://your-observiq-api")

traced = oiq.trace(
    groq.chat.completions.create,
    feature_name="support-summary",
)

response = traced(
    model="llama-3.3-70b-versatile",
    messages=[{"role": "user", "content": "Summarize this ticket..."}],
)
```

Model, prompt, completion, tokens, cost, latency and status are captured
automatically. Errors are recorded and re-raised, so your error handling
still runs.

### 3. For calls the SDK can't introspect

```python
with oiq.span(model="my-finetune", feature_name="invoice-parser") as span:
    span.set_input(prompt)
    result = call_your_model(prompt)
    span.set_output(result)
```

---

## Design notes

**Tracing never blocks the traced call.** `send()` puts the trace on an
in-memory queue and returns; a daemon thread does the HTTP work. If ObservIQ
is slow or down, your application is unaffected — traces are dropped with a
log line rather than backing up into the request path. This is the whole
point of the SDK, and it's covered by tests that assert a traced call stays
fast against an unreachable backend.

Short-lived processes should call `oiq.flush()` before exiting; long-running
servers don't need to.

**Cost is estimated, not authoritative.** Rates live in
[`pricing.py`](observiq-sdk/observiq_sdk/pricing.py) and are per million
tokens. Unknown models record `0.0` rather than a guessed default, so a
missing rate shows up as an obvious gap instead of a plausible wrong number.

**API keys are stored as SHA-256 hashes.** The raw key is shown once at
registration and never again. SHA-256 rather than bcrypt is deliberate: this
runs on every request and the input is 256 bits of CSPRNG output, not a
guessable password.

**Analytics page past Supabase's row cap.** A single `.select()` returns at
most 1000 rows, so aggregating one page silently under-reports every metric
for any team above that size.
[`fetch_all`](observiq-backend/app/utils/queries.py) pages until the table is
exhausted.

**Anomaly detection is LLM-based.** Threshold rules only catch what you
already knew to look for. `POST /anomalies/analyze` sends a window of recent
traces to Groq and asks what looks wrong. Everything it returns is treated as
untrusted: severities are validated against an allowlist, text is truncated
to column widths, and malformed rows are dropped.

---

## Supported providers

| Provider | Output | Tokens |
|---|---|---|
| Groq | ✅ | ✅ |
| OpenAI | ✅ | ✅ |
| Anthropic | ✅ | ✅ |
| Any OpenAI-compatible API | ✅ | ✅ |

Streaming responses are recorded with timing and status only — reading the
stream to capture the body would consume it before your code sees it.

---

## Running it locally

**Prerequisites:** Node.js 20+, Python 3.11+, a Supabase project.

### Database

Run the migrations in `observiq-backend/supabase/migrations/` in order,
through the Supabase SQL editor:

```
001_create_teams.sql
002_create_traces_table.sql
003_create_anomalies_table.sql
```

### Backend

```bash
cd observiq-backend
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # macOS / Linux
pip install -r requirements.txt
cp .env.example .env           # then fill it in
uvicorn app.main:app --reload --port 8000
```

Interactive API docs at `http://localhost:8000/docs`.

### Frontend

```bash
cd observiq-dashboard
npm install
echo "NEXT_PUBLIC_API_URL=http://localhost:8000" > .env.local
npm run dev
```

Sign up at `http://localhost:3000/signup`, save the API key you're shown, and
point the SDK at `http://localhost:8000`.

---

## Tests

```bash
cd observiq-backend && pip install -r requirements-dev.txt && pytest
```

```bash
cd observiq-sdk && pip install -e ".[dev]" && pytest
```

The backend suite runs against an in-memory fake of the Supabase client, so
it needs no credentials and no network.

---

## API reference

All endpoints except `/`, `/health` and `/teams/register` require:

```
Authorization: Bearer oiq_your_api_key
```

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/teams/register` | Create a team, returns the API key once |
| `GET` | `/teams/me` | Current team info |
| `POST` | `/traces` | Record a trace |
| `GET` | `/traces` | List traces (paginated, max 100/page) |
| `GET` | `/traces/{id}` | One trace in full |
| `GET` | `/analytics/overview` | Totals, success rate, p50/p95/p99 latency |
| `GET` | `/analytics/by-model` | Breakdown by model |
| `GET` | `/analytics/by-feature` | Breakdown by feature, most expensive first |
| `GET` | `/analytics/daily` | Last 7 days |
| `GET` | `/anomalies` | Detected anomalies |
| `POST` | `/anomalies/analyze` | Run LLM detection over recent traces |
| `PATCH` | `/anomalies/{id}/resolve` | Mark one resolved |
| `GET` | `/health` | Health check with database status |

---

## Database schema

**teams** — `id, name, email, api_key_hash, api_key_prefix, plan, created_at`

**traces** — `id, team_id, model, input, output, prompt_tokens,
completion_tokens, latency_ms, cost_usd, status, error_message, feature_name,
user_identifier, created_at`

**anomalies** — `id, team_id, severity, title, description,
affected_trace_ids, resolved, created_at`

---

## Deployment

**Backend → Railway.** Set the watch path to `/observiq-backend/**`, start
command `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, and add the
variables from `.env.example`. Set `CORS_ORIGINS` to your dashboard's origin
rather than leaving it at `*`.

**Frontend → Netlify.** Base directory `observiq-dashboard`, build command
`npm run build`, and `NEXT_PUBLIC_API_URL` pointing at the backend.

---

## Known limitations

- API keys don't expire and there's no rotation endpoint — a leaked key means
  creating a new team.
- The dashboard holds the API key in `localStorage`, so an XSS bug on the
  dashboard would expose it.
- No rate limiting on ingestion.
- Analytics aggregate in Python. `fetch_all` has a 100k-row ceiling; past
  that the aggregation belongs in SQL.

---

## License

MIT

Built by [Adarsh Gupta](https://github.com/AdarshXGupta07)
