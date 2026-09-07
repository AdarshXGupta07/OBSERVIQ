"""
ObservIQ client — the public surface of the SDK.

Two ways to instrument a call:

    # 1. Wrap the provider's method (zero changes at the call site)
    traced = oiq.trace(groq.chat.completions.create)
    response = traced(model="llama-3.3-70b-versatile", messages=[...])

    # 2. Context manager (for calls ObservIQ can't introspect)
    with oiq.span(model="gpt-4o-mini", feature_name="summary") as span:
        text = my_custom_call()
        span.set_output(text)
"""

import functools
import logging
import time
from typing import Any, Callable, Dict, Optional

from observiq_sdk.pricing import calculate_cost
from observiq_sdk.sender import TraceSender

logger = logging.getLogger(__name__)

# Prompts and completions are truncated before leaving the host app.
MAX_TEXT_LENGTH = 1000

DEFAULT_BASE_URL = "http://localhost:8000"


class Span:
    """
    A manually-recorded trace, yielded by ``ObservIQ.span()``.

    Latency, status and exceptions are captured automatically. Everything
    else is set on the span by the caller.
    """

    def __init__(
        self,
        model: str,
        feature_name: Optional[str] = None,
        user_identifier: Optional[str] = None,
    ):
        self.model = model
        self.feature_name = feature_name
        self.user_identifier = user_identifier

        self.input: Optional[str] = None
        self.output: Optional[str] = None
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.cost_usd: Optional[float] = None

        self.status = "success"
        self.error_message: Optional[str] = None
        self.latency_ms = 0

    def set_input(self, text: Optional[str]) -> "Span":
        self.input = _truncate(text)
        return self

    def set_output(self, text: Optional[str]) -> "Span":
        self.output = _truncate(text)
        return self

    def set_tokens(self, prompt_tokens: int = 0, completion_tokens: int = 0) -> "Span":
        self.prompt_tokens = prompt_tokens or 0
        self.completion_tokens = completion_tokens or 0
        return self

    def set_cost(self, cost_usd: float) -> "Span":
        """Override the computed cost — useful for models ObservIQ doesn't price."""
        self.cost_usd = cost_usd
        return self

    def to_payload(self) -> Dict[str, Any]:
        cost = self.cost_usd
        if cost is None:
            cost = calculate_cost(self.model, self.prompt_tokens, self.completion_tokens)

        return {
            "model": self.model,
            "input": self.input,
            "output": self.output,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "latency_ms": self.latency_ms,
            "cost_usd": cost,
            "status": self.status,
            "error_message": self.error_message,
            "feature_name": self.feature_name,
            "user_identifier": self.user_identifier,
        }


class _SpanContext:
    """Context manager returned by ``ObservIQ.span()``."""

    def __init__(self, client: "ObservIQ", span: Span):
        self._client = client
        self._span = span
        self._start = 0.0

    def __enter__(self) -> Span:
        self._start = time.perf_counter()
        return self._span

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        self._span.latency_ms = int((time.perf_counter() - self._start) * 1000)

        if exc_type is not None:
            self._span.status = "error"
            self._span.error_message = str(exc_value)

        if self._client.enabled:
            self._client.sender.send(self._span.to_payload())

        return False  # never suppress the caller's exception


class ObservIQ:
    """
    ObservIQ client.

        from observiq_sdk import ObservIQ

        oiq = ObservIQ(
            api_key="oiq_...",
            base_url="https://your-observiq-api.example.com",
        )

    Traces are queued in memory and sent by a background thread, so
    instrumenting a call adds no latency to it.
    """

    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        enabled: bool = True,
        timeout: float = 5.0,
        queue_size: int = 1000,
    ):
        """
        api_key    → your ObservIQ key (starts with ``oiq_``)
        base_url   → your ObservIQ API. Defaults to a local dev server.
        enabled    → set False to make every SDK call a no-op (tests, CI)
        timeout    → per-request network timeout for trace delivery
        queue_size → in-memory buffer; traces are dropped when it is full
        """
        self.api_key = api_key
        self.base_url = base_url
        self.enabled = enabled
        self.sender = TraceSender(
            api_key,
            base_url,
            timeout=timeout,
            queue_size=queue_size,
        )

    # ────────────────────────────────
    # Instrumentation
    # ────────────────────────────────

    def trace(
        self,
        func: Callable,
        feature_name: Optional[str] = None,
        user_identifier: Optional[str] = None,
    ) -> Callable:
        """
        Wrap a provider's completion method.

        The wrapper times the call, extracts model/tokens/cost from the
        response, queues a trace, and returns the response untouched.
        Exceptions propagate to the caller after being recorded.
        """

        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            if not self.enabled:
                return func(*args, **kwargs)

            start = time.perf_counter()
            response = None
            status = "success"
            error_msg = None

            try:
                response = func(*args, **kwargs)
                return response

            except Exception as exc:
                status = "error"
                error_msg = str(exc)
                raise  # the host app's error handling still runs

            finally:
                latency_ms = int((time.perf_counter() - start) * 1000)
                try:
                    payload = self._build_payload(
                        kwargs=kwargs,
                        response=response,
                        latency_ms=latency_ms,
                        status=status,
                        error_msg=error_msg,
                        feature_name=feature_name,
                        user_identifier=user_identifier,
                    )
                    self.sender.send(payload)
                except Exception as exc:  # noqa: BLE001
                    # Instrumentation must never mask the wrapped call.
                    logger.warning("ObservIQ: failed to record trace — %s", exc)

        return wrapper

    def span(
        self,
        model: str,
        feature_name: Optional[str] = None,
        user_identifier: Optional[str] = None,
    ) -> _SpanContext:
        """
        Record a trace for a call ObservIQ can't introspect automatically.

            with oiq.span(model="gpt-4o-mini", feature_name="summary") as span:
                span.set_input(prompt)
                result = my_custom_call(prompt)
                span.set_output(result)
        """
        return _SpanContext(
            self,
            Span(
                model=model,
                feature_name=feature_name,
                user_identifier=user_identifier,
            ),
        )

    def flush(self, timeout: float = 3.0) -> bool:
        """
        Wait for queued traces to be delivered.

        Runs automatically at interpreter exit. Call it explicitly in
        short-lived processes (scripts, serverless handlers) that may exit
        before the background worker drains the queue.
        """
        return self.sender.flush(timeout)

    # ────────────────────────────────
    # Response parsing
    # ────────────────────────────────

    def _build_payload(
        self,
        kwargs: dict,
        response: Any,
        latency_ms: int,
        status: str,
        error_msg: Optional[str],
        feature_name: Optional[str],
        user_identifier: Optional[str],
    ) -> Dict[str, Any]:
        model = kwargs.get("model") or "unknown"

        span = Span(model, feature_name, user_identifier)
        span.latency_ms = latency_ms
        span.status = status
        span.error_message = error_msg
        span.set_input(_extract_input(kwargs))

        if response is not None:
            output, prompt_tokens, completion_tokens = _extract_response(response)
            span.set_output(output)
            span.set_tokens(prompt_tokens, completion_tokens)

        return span.to_payload()


# ────────────────────────────────
# Extraction helpers
# ────────────────────────────────

def _truncate(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    return str(text)[:MAX_TEXT_LENGTH]


def _extract_input(kwargs: dict) -> Optional[str]:
    """
    Pull the prompt out of the request.

    Handles the OpenAI/Groq ``messages`` list and Anthropic's separate
    ``system`` parameter. Returns the last user message, which is the one
    that actually varies between calls.
    """
    messages = kwargs.get("messages") or []

    for msg in reversed(messages):
        if not isinstance(msg, dict) or msg.get("role") != "user":
            continue

        content = msg.get("content")
        if isinstance(content, str):
            return content
        # Anthropic and OpenAI vision send content as a list of blocks.
        if isinstance(content, list):
            parts = [
                block.get("text", "")
                for block in content
                if isinstance(block, dict) and block.get("type") == "text"
            ]
            if parts:
                return " ".join(parts)

    # Fall back to a plain prompt kwarg (legacy completion APIs).
    prompt = kwargs.get("prompt")
    return prompt if isinstance(prompt, str) else None


def _extract_response(response: Any):
    """
    Pull output text and token counts from a provider response.

    Supports OpenAI/Groq (``choices`` + ``usage.prompt_tokens``) and
    Anthropic (``content`` + ``usage.input_tokens``). Streaming responses
    are recognised and recorded with latency and status only, since the
    body is not available without consuming the caller's iterator.

    Returns ``(output_text, prompt_tokens, completion_tokens)``.
    """
    # A streaming response is an iterator with no usable body. Consuming it
    # here would steal the stream from the caller, so record nothing.
    if _is_stream(response):
        logger.debug("ObservIQ: streaming response — recording timing only")
        return None, 0, 0

    output = None
    prompt_tokens = 0
    completion_tokens = 0

    try:
        # OpenAI / Groq / any OpenAI-compatible API
        choices = getattr(response, "choices", None)
        if choices:
            message = getattr(choices[0], "message", None)
            if message is not None:
                output = getattr(message, "content", None)
            else:
                # Legacy completions API
                output = getattr(choices[0], "text", None)

        # Anthropic returns a list of content blocks
        if output is None:
            blocks = getattr(response, "content", None)
            if isinstance(blocks, list):
                output = "".join(
                    getattr(b, "text", "") or "" for b in blocks
                ) or None

        usage = getattr(response, "usage", None)
        if usage is not None:
            # OpenAI/Groq naming, then Anthropic naming
            prompt_tokens = (
                getattr(usage, "prompt_tokens", None)
                or getattr(usage, "input_tokens", None)
                or 0
            )
            completion_tokens = (
                getattr(usage, "completion_tokens", None)
                or getattr(usage, "output_tokens", None)
                or 0
            )

    except Exception as exc:  # noqa: BLE001
        # An unrecognised response shape still produces a usable trace.
        logger.debug("ObservIQ: could not parse response — %s", exc)

    return output, prompt_tokens, completion_tokens


def _is_stream(response: Any) -> bool:
    """A response we must not consume: iterable, but not a parsed body."""
    if hasattr(response, "choices") or hasattr(response, "usage"):
        return False
    return hasattr(response, "__next__") or hasattr(response, "__stream__")
