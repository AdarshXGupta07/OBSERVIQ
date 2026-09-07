# ObservIQ SDK

> Trace every LLM call in production — latency, tokens, cost, errors.

[![PyPI version](https://badge.fury.io/py/observiq-sdk.svg)](https://pypi.org/project/observiq-sdk/)
[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](https://opensource.org/licenses/MIT)

Part of [ObservIQ](https://github.com/AdarshXGupta07/OBSERVIQ) — this is the
Python client. You'll also need the API running (self-host it from the same
repo) and a key from its `/teams/register` endpoint.

## Install

```bash
pip install observiq-sdk
```

## Use

Wrap the method your provider already gives you. The call site doesn't
change and the response comes back untouched.

```python
from groq import Groq
from observiq_sdk import ObservIQ

groq = Groq(api_key="gsk_...")
oiq = ObservIQ(api_key="oiq_...", base_url="https://your-observiq-api")

traced = oiq.trace(groq.chat.completions.create)

response = traced(
    model="llama-3.3-70b-versatile",
    messages=[{"role": "user", "content": "Hello!"}],
)

print(response.choices[0].message.content)
```

Captured automatically: model, prompt, completion, prompt/completion tokens,
estimated cost, latency, and success/error status. Prompts and completions
are truncated to 1000 characters before leaving your process.

### Attributing traces

```python
traced = oiq.trace(
    groq.chat.completions.create,
    feature_name="customer_support",
    user_identifier="user_123",
)
```

### Errors

Recorded and re-raised — your error handling is unaffected.

```python
try:
    traced(model="llama-3.3-70b-versatile", messages=[...])
except Exception:
    # already recorded as status="error" with the message
    raise
```

### Calls the SDK can't introspect

```python
with oiq.span(model="my-finetune", feature_name="invoice-parser") as span:
    span.set_input(prompt)
    result = call_your_model(prompt)
    span.set_output(result)
    span.set_tokens(prompt_tokens=120, completion_tokens=40)
```

Latency, status and exceptions are captured by the context manager.

### Turning it off

```python
oiq = ObservIQ(api_key="oiq_...", enabled=False)  # every call becomes a no-op
```

## It never blocks your call

`send()` puts the trace on an in-memory queue and returns immediately; a
daemon thread does the HTTP work. If ObservIQ is slow or unreachable, your
application is unaffected — traces are dropped with a log warning rather than
backing up into your request path.

Short-lived processes should flush before exiting:

```python
oiq.flush()  # also runs automatically at interpreter exit
```

Long-running servers don't need to.

## Providers

| Provider | Output | Tokens |
|---|---|---|
| Groq | ✅ | ✅ |
| OpenAI | ✅ | ✅ |
| Anthropic | ✅ | ✅ |
| Any OpenAI-compatible API | ✅ | ✅ |

Streaming responses are recorded with timing and status only — consuming the
stream to capture the body would take it away from your code.

## Cost estimation

Rates are per million tokens and live in `observiq_sdk.pricing.PRICING`.
Providers change prices without notice, so treat the numbers as a strong
estimate for spotting trends, not as a billing source of truth.

Unknown models record `0.0` rather than a guessed default. To add one:

```python
from observiq_sdk import PRICING

PRICING["my-model"] = (0.30, 0.90)  # (input $/1M, output $/1M)
```

Or set it per call with `span.set_cost(...)`.

## Configuration

| Argument | Default | |
|---|---|---|
| `api_key` | required | Your ObservIQ key (`oiq_...`) |
| `base_url` | `http://localhost:8000` | Your ObservIQ API |
| `enabled` | `True` | `False` makes every call a no-op |
| `timeout` | `5.0` | Per-request network timeout |
| `queue_size` | `1000` | Buffer size; traces drop when full |

## Tests

```bash
pip install -e ".[dev]"
pytest
```

## License

MIT © Adarsh Gupta
