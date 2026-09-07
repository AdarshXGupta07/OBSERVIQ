"""Tracing behaviour: what gets captured, and what the host app sees."""

import time

import pytest

from observiq_sdk import ObservIQ
from tests.conftest import FakeAnthropicResponse, FakeOpenAIResponse


def make_client(collector, **kwargs):
    return ObservIQ(api_key="oiq_test", base_url=collector.url, **kwargs)


def one_trace(collector, timeout=3.0):
    """Wait for exactly one delivered trace and return its body."""
    deadline = time.time() + timeout
    while time.time() < deadline and not collector.received:
        time.sleep(0.01)
    assert collector.received, "no trace was delivered"
    return collector.received[0]["body"]


# ── wrapping provider calls ──

def test_openai_shaped_response_is_captured(collector):
    oiq = make_client(collector)

    def fake_create(model=None, messages=None, **kw):
        return FakeOpenAIResponse("the answer", prompt_tokens=100, completion_tokens=50)

    traced = oiq.trace(fake_create, feature_name="summary", user_identifier="u1")
    traced(model="gpt-4o-mini", messages=[{"role": "user", "content": "the question"}])
    oiq.flush()

    body = one_trace(collector)
    assert body["model"] == "gpt-4o-mini"
    assert body["input"] == "the question"
    assert body["output"] == "the answer"
    assert body["prompt_tokens"] == 100
    assert body["completion_tokens"] == 50
    assert body["status"] == "success"
    assert body["feature_name"] == "summary"
    assert body["user_identifier"] == "u1"


def test_anthropic_shaped_response_is_captured(collector):
    """Anthropic uses content blocks and input/output_tokens, not choices."""
    oiq = make_client(collector)

    def fake_create(model=None, messages=None, **kw):
        return FakeAnthropicResponse("claude says hi", input_tokens=80, output_tokens=20)

    oiq.trace(fake_create)(
        model="claude-3-5-sonnet-20241022",
        messages=[{"role": "user", "content": "hello"}],
    )
    oiq.flush()

    body = one_trace(collector)
    assert body["output"] == "claude says hi"
    assert body["prompt_tokens"] == 80
    assert body["completion_tokens"] == 20


def test_response_is_returned_unchanged(collector):
    oiq = make_client(collector)
    expected = FakeOpenAIResponse("payload")

    result = oiq.trace(lambda **kw: expected)(model="gpt-4o", messages=[])
    oiq.flush()

    assert result is expected


def test_exception_propagates_and_is_recorded(collector):
    oiq = make_client(collector)

    def failing(**kwargs):
        raise RuntimeError("upstream exploded")

    with pytest.raises(RuntimeError, match="upstream exploded"):
        oiq.trace(failing)(model="gpt-4o", messages=[{"role": "user", "content": "q"}])

    oiq.flush()
    body = one_trace(collector)
    assert body["status"] == "error"
    assert body["error_message"] == "upstream exploded"


def test_api_key_is_sent_as_bearer_token(collector):
    oiq = make_client(collector)
    oiq.trace(lambda **kw: FakeOpenAIResponse())(model="gpt-4o", messages=[])
    oiq.flush()

    assert collector.received[0]["authorization"] == "Bearer oiq_test"
    assert collector.received[0]["path"] == "/traces"


def test_disabled_client_sends_nothing(collector):
    oiq = make_client(collector, enabled=False)
    result = oiq.trace(lambda **kw: FakeOpenAIResponse("still works"))(model="gpt-4o")
    oiq.flush()

    assert result.choices[0].message.content == "still works"
    assert collector.received == []


def test_unparseable_response_still_records_timing(collector):
    """An unrecognised provider shape must not lose the trace."""
    oiq = make_client(collector)

    oiq.trace(lambda **kw: object())(
        model="some-new-model",
        messages=[{"role": "user", "content": "q"}],
    )
    oiq.flush()

    body = one_trace(collector)
    assert body["model"] == "some-new-model"
    assert body["status"] == "success"
    assert body["output"] is None


def test_streaming_response_is_not_consumed(collector):
    """Reading the stream here would steal it from the caller."""
    oiq = make_client(collector)
    chunks = iter(["a", "b", "c"])

    stream = oiq.trace(lambda **kw: chunks)(model="gpt-4o", messages=[])
    oiq.flush()

    assert list(stream) == ["a", "b", "c"], "the caller's stream was consumed"
    assert one_trace(collector)["output"] is None


def test_long_text_is_truncated(collector):
    oiq = make_client(collector)
    huge = "x" * 5000

    oiq.trace(lambda **kw: FakeOpenAIResponse(huge))(
        model="gpt-4o",
        messages=[{"role": "user", "content": huge}],
    )
    oiq.flush()

    body = one_trace(collector)
    assert len(body["input"]) == 1000
    assert len(body["output"]) == 1000


def test_multimodal_content_blocks_are_extracted(collector):
    oiq = make_client(collector)

    oiq.trace(lambda **kw: FakeOpenAIResponse())(
        model="gpt-4o",
        messages=[{
            "role": "user",
            "content": [
                {"type": "text", "text": "what is in this image"},
                {"type": "image_url", "image_url": {"url": "..."}},
            ],
        }],
    )
    oiq.flush()

    assert one_trace(collector)["input"] == "what is in this image"


# ── span context manager ──

def test_span_records_output_and_status(collector):
    oiq = make_client(collector)

    with oiq.span(model="gpt-4o-mini", feature_name="custom") as span:
        span.set_input("prompt text")
        span.set_output("result text")
        span.set_tokens(prompt_tokens=10, completion_tokens=5)

    oiq.flush()
    body = one_trace(collector)
    assert body["input"] == "prompt text"
    assert body["output"] == "result text"
    assert body["feature_name"] == "custom"
    assert body["status"] == "success"


def test_span_records_exception_and_reraises(collector):
    oiq = make_client(collector)

    with pytest.raises(ValueError, match="bad prompt"):
        with oiq.span(model="gpt-4o-mini") as span:
            span.set_input("q")
            raise ValueError("bad prompt")

    oiq.flush()
    body = one_trace(collector)
    assert body["status"] == "error"
    assert body["error_message"] == "bad prompt"


def test_span_measures_latency(collector):
    oiq = make_client(collector)

    with oiq.span(model="gpt-4o-mini"):
        time.sleep(0.05)

    oiq.flush()
    assert one_trace(collector)["latency_ms"] >= 40
