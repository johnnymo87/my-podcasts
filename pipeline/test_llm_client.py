from __future__ import annotations

import json

import pytest
import requests

from pipeline import llm_client
from pipeline.llm_client import LLMError, complete


class FakeResponse:
    """A streamed ``requests`` response: context manager + SSE lines."""

    def __init__(self, status_code=200, lines=(), text="", raise_in_stream=None):
        self.status_code = status_code
        self.text = text
        self._lines = list(lines)
        self._raise = raise_in_stream

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_lines(self, decode_unicode=False):
        # The client splits bytes itself (see llm_client._iter_events).
        assert decode_unicode is False
        for line in self._lines:
            yield line.encode("utf-8")
        if self._raise is not None:
            raise self._raise


def _sse(event_type: str, payload: dict) -> list[str]:
    return [f"event: {event_type}", "data: " + json.dumps(payload), ""]


def _text_delta(text: str) -> list[str]:
    return _sse(
        "content_block_delta",
        {
            "type": "content_block_delta",
            "index": 1,
            "delta": {"type": "text_delta", "text": text},
        },
    )


def _thinking_delta(text: str) -> list[str]:
    return _sse(
        "content_block_delta",
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "thinking_delta", "thinking": text},
        },
    )


def _message_delta(stop_reason: str) -> list[str]:
    return _sse(
        "message_delta",
        {"type": "message_delta", "delta": {"stop_reason": stop_reason}},
    )


def _message_stop() -> list[str]:
    return _sse("message_stop", {"type": "message_stop"})


def _ok_stream(*texts: str, stop_reason: str = "end_turn") -> list[str]:
    lines = _sse("message_start", {"type": "message_start", "message": {}})
    lines += _thinking_delta("hmm, let me think")
    for t in texts:
        lines += _text_delta(t)
    lines += _message_delta(stop_reason)
    lines += _message_stop()
    return lines


class FakePost:
    """Stand-in for ``requests.post``: replays a queue of responses/errors."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls: list[dict] = []

    def __call__(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        outcome = self.outcomes[min(len(self.calls), len(self.outcomes)) - 1]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


@pytest.fixture
def post(monkeypatch):
    """Install a FakePost; no real sleeping."""

    def install(*outcomes) -> FakePost:
        fake = FakePost(*outcomes)
        monkeypatch.setattr("pipeline.llm_client.requests.post", fake)
        return fake

    monkeypatch.setattr("pipeline.llm_client.time.sleep", lambda s: None)
    return install


def test_text_deltas_are_concatenated_and_thinking_is_ignored(post):
    fake = post(FakeResponse(lines=_ok_stream("Hello, ", "world.")))

    out = complete("PROMPT", timeout_s=60, label="t")

    assert out == "Hello, world."
    assert "hmm" not in out
    assert len(fake.calls) == 1


def test_request_body_and_headers(post):
    fake = post(FakeResponse(lines=_ok_stream("ok")))

    complete("PROMPT TEXT", timeout_s=60, label="t")

    call = fake.calls[0]
    assert call["url"] == f"{llm_client.base_url()}/v1/messages"
    body = call["json"]
    assert body["model"] == "claude-opus-5-5"
    assert body["stream"] is True
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"] == {"effort": "medium"}
    assert body["messages"] == [{"role": "user", "content": "PROMPT TEXT"}]
    assert call["stream"] is True
    assert call["headers"]["anthropic-version"] == "2023-06-01"
    assert "x-api-key" in call["headers"]


def test_non_data_lines_and_blank_data_are_skipped(post):
    lines = [": ping", "data:", "event: x"] + _ok_stream("fine")
    post(FakeResponse(lines=lines))

    assert complete("p", timeout_s=60, label="t") == "fine"


def test_max_tokens_stop_reason_is_an_error(post):
    post(FakeResponse(lines=_ok_stream("half a scr", stop_reason="max_tokens")))

    with pytest.raises(LLMError, match="max_tokens"):
        complete("p", timeout_s=60, label="t")


def test_missing_message_stop_is_an_error(post):
    lines = _text_delta("truncated") + _message_delta("end_turn")
    post(FakeResponse(lines=lines))

    with pytest.raises(LLMError, match="message_stop"):
        complete("p", timeout_s=60, label="t")


def test_llm_error_is_a_runtime_error():
    assert issubclass(LLMError, RuntimeError)


def test_http_400_is_not_retried(post):
    fake = post(FakeResponse(status_code=400, text="bad request body"))

    with pytest.raises(LLMError, match="HTTP 400"):
        complete("p", timeout_s=60, label="t")

    assert len(fake.calls) == 1


def test_http_529_then_success_is_retried(post):
    fake = post(
        FakeResponse(status_code=529, text="overloaded"),
        FakeResponse(lines=_ok_stream("recovered")),
    )

    assert complete("p", timeout_s=600, label="t") == "recovered"
    assert len(fake.calls) == 2


def test_connection_error_is_retried_then_gives_up(post):
    fake = post(requests.ConnectionError("refused"))

    with pytest.raises(LLMError, match="refused"):
        complete("p", timeout_s=600, label="t")

    # One call plus one retry per entry in the backoff schedule.
    assert len(fake.calls) == 4


def test_overloaded_error_event_before_text_is_retried(post):
    err = _sse(
        "error",
        {
            "type": "error",
            "error": {"type": "overloaded_error", "message": "Overloaded"},
        },
    )
    fake = post(
        FakeResponse(lines=err),
        FakeResponse(lines=_ok_stream("second try")),
    )

    assert complete("p", timeout_s=600, label="t") == "second try"
    assert len(fake.calls) == 2


def test_error_event_after_text_is_not_retried(post):
    err = _sse(
        "error",
        {
            "type": "error",
            "error": {"type": "overloaded_error", "message": "Overloaded"},
        },
    )
    fake = post(FakeResponse(lines=_text_delta("partial") + err))

    with pytest.raises(LLMError, match="overloaded_error"):
        complete("p", timeout_s=600, label="t")

    assert len(fake.calls) == 1


def test_non_retryable_error_event_raises_at_once(post):
    err = _sse(
        "error",
        {
            "type": "error",
            "error": {"type": "invalid_request_error", "message": "nope"},
        },
    )
    fake = post(FakeResponse(lines=err))

    with pytest.raises(LLMError, match="invalid_request_error"):
        complete("p", timeout_s=600, label="t")

    assert len(fake.calls) == 1


def test_stream_break_before_text_is_retried_after_text_is_not(post):
    broken_early = FakeResponse(raise_in_stream=requests.ConnectionError("reset"))
    fake = post(broken_early, FakeResponse(lines=_ok_stream("ok")))
    assert complete("p", timeout_s=600, label="t") == "ok"
    assert len(fake.calls) == 2

    broken_late = FakeResponse(
        lines=_text_delta("partial"), raise_in_stream=requests.ConnectionError("reset")
    )
    fake = post(broken_late)
    with pytest.raises(LLMError, match="mid-reply"):
        complete("p", timeout_s=600, label="t")
    assert len(fake.calls) == 1


def test_unparseable_event_is_an_error(post):
    post(FakeResponse(lines=["data: {not json"]))

    with pytest.raises(LLMError, match="unparseable"):
        complete("p", timeout_s=60, label="t")


def test_deadline_exceeded_mid_stream_is_an_error(post, monkeypatch):
    # First read (computing the deadline) is at t=0; every later read is past it.
    ticks = iter([0.0, 0.0] + [10_000.0] * 50)
    monkeypatch.setattr("pipeline.llm_client.time.monotonic", lambda: next(ticks))
    fake = post(FakeResponse(lines=_ok_stream("never delivered")))

    with pytest.raises(LLMError, match="deadline"):
        complete("p", timeout_s=30, label="t")

    assert len(fake.calls) == 1


def test_deadline_already_past_makes_no_request(post, monkeypatch):
    ticks = iter([0.0] + [10_000.0] * 50)
    monkeypatch.setattr("pipeline.llm_client.time.monotonic", lambda: next(ticks))
    fake = post(FakeResponse(lines=_ok_stream("x")))

    with pytest.raises(LLMError, match="deadline"):
        complete("p", timeout_s=30, label="t")

    assert fake.calls == []


def test_retry_that_would_cross_the_deadline_gives_up(post):
    fake = post(FakeResponse(status_code=529, text="overloaded"))

    # Shorter than the first backoff delay (5 s): no point sleeping.
    with pytest.raises(LLMError, match="HTTP 529"):
        complete("p", timeout_s=1, label="t")

    assert len(fake.calls) == 1


def test_line_separator_chars_inside_text_do_not_split_events(monkeypatch):
    """A raw U+2028/U+0085 inside a JSON text delta must not break the line."""
    lines = (
        _sse("message_start", {"type": "message_start", "message": {}})
        + [
            "data: "
            + json.dumps(
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": "a\u2028b\u0085c"},
                },
                ensure_ascii=False,
            ),
            "",
        ]
        + _sse(
            "message_delta",
            {"type": "message_delta", "delta": {"stop_reason": "end_turn"}},
        )
        + _sse("message_stop", {"type": "message_stop"})
    )
    monkeypatch.setattr(
        llm_client.requests, "post", lambda *a, **k: FakeResponse(lines=lines)
    )
    assert llm_client.complete("p", timeout_s=60, label="t") == "a\u2028b\u0085c"
