"""One-shot model completions for the spoken-briefing writers.

Every writer in this pipeline (the daily Rundown and FP Digest writers, the
transcript and audio report writers, the one-off report writer and the legacy
Levine summarizer) sends ONE self-contained instruction and reads ONE reply. None
of them needs an agent: no tools, no files, no follow-up turns. So this module
makes a single Anthropic Messages API call and returns the reply text.

It replaced ``pipeline/opencode_client.py`` (bead ``my-podcasts-5fv``). The
OpenCode serve that module talked to was retired on devbox by workstation#1119,
and the daily writers failed with ConnectionRefused on 127.0.0.1:4096 until this
landed. The thinking level is the one OpenCode used (the build agent's
``medium`` variant). The model was OpenCode's ``claude-opus-5-5`` at first and
moved to ``claude-opus-5-6`` on 2026-12-23, once the proxy served it (bead
``my-podcasts-73f``).

**Transport.** The call goes to the local TeamClaude proxy (the same one
goose-serve uses as ``ANTHROPIC_HOST``), which holds the Claude credentials and
rotates accounts; the pipeline holds no Anthropic key. ``MY_PODCASTS_LLM_URL``,
``MY_PODCASTS_LLM_MODEL`` and ``MY_PODCASTS_LLM_EFFORT`` override the defaults.

**Streaming, with a wall-clock deadline.** The reply is streamed (server-sent
events) so a long script never waits on one giant response, and the deadline is
checked between events, so a stream that trickles cannot run past
``timeout_s`` by more than one read timeout. A reply that did not finish
normally (``stop_reason`` other than ``end_turn``, e.g. ``max_tokens``) is an
error: a truncated reply can still contain an unclosed ``<script>`` block that
the parser would otherwise recover as a half script.

**Retries.** A failure before any reply text arrived (connection refused, HTTP
429/5xx/529, an ``overloaded_error`` event) is retried a few times with backoff,
inside the same deadline. Anything else raises ``LLMError`` at once; the job
retry path above this module handles it from there.
"""

from __future__ import annotations

import json
import os
import time

import requests


LLM_URL = os.environ.get("MY_PODCASTS_LLM_URL", "http://127.0.0.1:3457")
LLM_MODEL = os.environ.get("MY_PODCASTS_LLM_MODEL", "claude-opus-5-6")
LLM_EFFORT = os.environ.get("MY_PODCASTS_LLM_EFFORT", "medium")
# The proxy injects the real credentials; this placeholder is what goose-serve
# sends it too. The API requires the header to be present.
_API_KEY = os.environ.get("MY_PODCASTS_LLM_API_KEY", "teamclaude-managed")
MAX_TOKENS = 64000
_CONNECT_TIMEOUT_S = 10.0
_READ_TIMEOUT_S = 120.0
_RETRY_DELAYS_S = (5.0, 20.0, 60.0)
_RETRYABLE_STATUS = frozenset({408, 409, 429, 500, 502, 503, 504, 529})
_RETRYABLE_ERROR_TYPES = frozenset(
    {"overloaded_error", "rate_limit_error", "api_error"}
)


class LLMError(RuntimeError):
    """The model call failed or returned an unusable reply."""


class _Retryable(LLMError):
    pass


def base_url() -> str:
    return LLM_URL.rstrip("/")


def _request_body(prompt: str) -> dict:
    return {
        "model": LLM_MODEL,
        "max_tokens": MAX_TOKENS,
        "stream": True,
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": LLM_EFFORT},
        "messages": [{"role": "user", "content": prompt}],
    }


def _headers() -> dict[str, str]:
    return {
        "x-api-key": _API_KEY,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }


def _iter_events(resp: requests.Response, deadline: float, label: str):
    """Yield parsed SSE ``data:`` payloads, enforcing the wall-clock deadline."""
    # Split on bytes, not str: str.splitlines() would also break a line at
    # U+2028/U+2029/U+0085 inside a JSON text delta.
    for raw_bytes in resp.iter_lines():
        raw = raw_bytes.decode("utf-8") if isinstance(raw_bytes, bytes) else raw_bytes
        if time.monotonic() > deadline:
            raise LLMError(f"{label}: model reply exceeded its deadline")
        if not raw or not raw.startswith("data:"):
            continue
        data = raw[len("data:") :].strip()
        if not data:
            continue
        try:
            yield json.loads(data)
        except ValueError as exc:
            raise LLMError(f"{label}: unparseable stream event: {data[:200]}") from exc


def _one_call(prompt: str, deadline: float, label: str) -> str:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise LLMError(f"{label}: model reply exceeded its deadline")
    try:
        resp = requests.post(
            f"{base_url()}/v1/messages",
            json=_request_body(prompt),
            headers=_headers(),
            stream=True,
            timeout=(_CONNECT_TIMEOUT_S, min(_READ_TIMEOUT_S, remaining)),
        )
    except requests.RequestException as exc:
        raise _Retryable(f"{label}: model request failed: {exc}") from exc
    with resp:
        if resp.status_code != 200:
            detail = resp.text[:500]
            msg = f"{label}: model request returned HTTP {resp.status_code}: {detail}"
            if resp.status_code in _RETRYABLE_STATUS:
                raise _Retryable(msg)
            raise LLMError(msg)
        texts: list[str] = []
        stop_reason: str | None = None
        finished = False
        try:
            for event in _iter_events(resp, deadline, label):
                etype = event.get("type")
                if etype == "content_block_delta":
                    delta = event.get("delta") or {}
                    if delta.get("type") == "text_delta":
                        texts.append(delta.get("text", ""))
                elif etype == "message_delta":
                    stop_reason = (event.get("delta") or {}).get(
                        "stop_reason", stop_reason
                    )
                elif etype == "message_stop":
                    finished = True
                    break
                elif etype == "error":
                    err = event.get("error") or {}
                    msg = (
                        f"{label}: model stream error "
                        f"{err.get('type')}: {err.get('message')}"
                    )
                    if err.get("type") in _RETRYABLE_ERROR_TYPES and not texts:
                        raise _Retryable(msg)
                    raise LLMError(msg)
        except requests.RequestException as exc:
            # A stream that broke before any text is as good as never started.
            if not texts:
                raise _Retryable(f"{label}: model stream failed: {exc}") from exc
            raise LLMError(f"{label}: model stream broke mid-reply: {exc}") from exc
    if not finished:
        raise LLMError(f"{label}: model stream ended without message_stop")
    if stop_reason != "end_turn":
        raise LLMError(
            f"{label}: model reply did not finish normally (stop_reason={stop_reason})"
        )
    return "".join(texts)


def complete(prompt: str, *, timeout_s: float, label: str) -> str:
    """Send ``prompt`` as one user turn and return the reply text.

    Raises ``LLMError`` on any failure, including running past ``timeout_s``
    of wall-clock time (retries included).
    """
    deadline = time.monotonic() + timeout_s
    attempt = 0
    while True:
        try:
            return _one_call(prompt, deadline, label)
        except _Retryable as exc:
            if attempt >= len(_RETRY_DELAYS_S):
                raise LLMError(str(exc)) from exc
            delay = _RETRY_DELAYS_S[attempt]
            attempt += 1
            if time.monotonic() + delay >= deadline:
                raise LLMError(str(exc)) from exc
            print(f"warning: {exc}; retrying in {delay:.0f}s", flush=True)
            time.sleep(delay)
