"""
The contract that matters most: instrumentation must not slow down or
break the application being instrumented.
"""

import time

from observiq_sdk import ObservIQ
from observiq_sdk.sender import TraceSender
from tests.conftest import FakeOpenAIResponse


TRACE = {"model": "gpt-4o", "status": "success"}


def test_send_does_not_block_the_caller():
    """
    Point at a black-hole address so no connection can be established.
    send() must still return immediately — the whole reason the worker
    thread exists.
    """
    sender = TraceSender("oiq_test", "http://192.0.2.1:9999", timeout=5.0)

    start = time.perf_counter()
    for _ in range(20):
        sender.send(dict(TRACE))
    elapsed = time.perf_counter() - start

    assert elapsed < 0.5, f"send() blocked for {elapsed:.2f}s"


def test_traced_call_is_not_slowed_by_an_unreachable_backend():
    oiq = ObservIQ(api_key="oiq_test", base_url="http://192.0.2.1:9999", timeout=5.0)
    traced = oiq.trace(lambda **kw: FakeOpenAIResponse())

    start = time.perf_counter()
    result = traced(model="gpt-4o", messages=[{"role": "user", "content": "q"}])
    elapsed = time.perf_counter() - start

    assert result is not None
    assert elapsed < 0.5, f"traced call took {elapsed:.2f}s with the backend down"


def test_backend_errors_never_reach_the_host_app(collector):
    collector.respond_with = 500
    oiq = ObservIQ(api_key="oiq_test", base_url=collector.url)

    result = oiq.trace(lambda **kw: FakeOpenAIResponse("fine"))(model="gpt-4o")
    oiq.flush()

    assert result.choices[0].message.content == "fine"


def test_queue_overflow_drops_instead_of_blocking():
    sender = TraceSender("oiq_test", "http://192.0.2.1:9999", queue_size=5, timeout=5.0)

    start = time.perf_counter()
    for _ in range(200):
        sender.send(dict(TRACE))
    elapsed = time.perf_counter() - start

    assert elapsed < 1.0, "send() blocked once the queue filled"
    assert sender.dropped_count > 0


def test_flush_delivers_queued_traces(collector):
    sender = TraceSender("oiq_test", collector.url)
    for i in range(10):
        sender.send({"model": f"m{i}", "status": "success"})

    assert sender.flush(timeout=5.0) is True
    assert len(collector.received) == 10


def test_flush_returns_true_when_nothing_was_sent():
    sender = TraceSender("oiq_test", "http://192.0.2.1:9999")
    assert sender.flush(timeout=0.5) is True


def test_traces_arrive_in_order(collector):
    sender = TraceSender("oiq_test", collector.url)
    for i in range(15):
        sender.send({"model": f"model-{i}", "status": "success"})
    sender.flush(timeout=5.0)

    models = [r["body"]["model"] for r in collector.received]
    assert models == [f"model-{i}" for i in range(15)]
