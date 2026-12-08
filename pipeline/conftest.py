"""Shared pytest fixtures for the pipeline test suite."""

from __future__ import annotations

import builtins
import contextlib
import io
import os
import sqlite3
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
import requests


_PERSIST = "/persist"
_WRITE_MODE_CHARS = frozenset("wax+")


def _under_persist(path: object) -> bool:
    """Is ``path`` at or below /persist (``..`` resolved, symlinks not)?"""
    if isinstance(path, int):  # an already-open file descriptor
        return False
    try:
        text = os.path.abspath(os.fsdecode(os.fspath(path)))  # type: ignore[arg-type]
    except TypeError:
        return False
    return text == _PERSIST or text.startswith(_PERSIST + "/")


def _opens_for_write(mode: object) -> bool:
    return isinstance(mode, str) and not _WRITE_MODE_CHARS.isdisjoint(mode)


@contextlib.contextmanager
def persist_write_guard():
    """Refuse (and record) any write-open or mkdir under /persist.

    Patches the entry points a test could reach a write through: ``open``
    (builtin and ``io``), ``Path.open``/``write_text``/``write_bytes``/``mkdir``,
    ``os.mkdir`` and ``os.makedirs``. Reads are allowed. Every refusal is also
    appended to the yielded list so the caller can fail the test even when the
    code under test swallowed the ``AssertionError`` (manifest writes do, by
    design).

    Also refused: ``sqlite3.connect`` to a path there (it creates the file),
    ``os.open`` with a write/create flag, and ``Path.touch``.

    Not a sandbox. Known gaps, accepted: a subprocess; ``shutil`` helpers that
    go through ``os.open`` *read* flags then write by fd; a path spelled
    ``//persist/...`` (POSIX keeps two leading slashes distinct, ``abspath``
    does not collapse them); a relative path resolved against a cwd under
    /persist; a path reached through a symlink (``..`` is resolved lexically,
    symlinks are not); a ``TMPDIR`` that points under /persist; a ``sqlite3``
    URI (``file:/persist/x?mode=rwc`` with ``uri=True``, which is not a path);
    and any call that takes ``dir_fd=`` (the path is then relative to a
    descriptor, not to a location this check can see). It is a
    tripwire for the ordinary accidents (an unredirected archive root, a
    default cache dir, a state DB), not a defence against a hostile test.
    """
    violations: list[str] = []

    def refuse(what: str, path: object) -> AssertionError:
        message = (
            f"A test tried to {what} {os.fspath(path)!r} (under {_PERSIST}). "  # type: ignore[arg-type]
            "Redirect the path into tmp_path, or mark the test allow_persist."
        )
        violations.append(message)
        return AssertionError(message)

    real_open = builtins.open
    real_io_open = io.open
    real_path_open = Path.open
    real_write_text = Path.write_text
    real_write_bytes = Path.write_bytes
    real_mkdir = Path.mkdir
    real_os_mkdir = os.mkdir
    real_makedirs = os.makedirs
    real_os_open = os.open
    real_touch = Path.touch
    real_sqlite_connect = sqlite3.connect
    write_flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC

    def guarded_open(file, mode="r", *args, **kwargs):
        if _opens_for_write(mode) and _under_persist(file):
            raise refuse("open for writing", file)
        return real_open(file, mode, *args, **kwargs)

    def guarded_io_open(file, mode="r", *args, **kwargs):
        if _opens_for_write(mode) and _under_persist(file):
            raise refuse("open for writing", file)
        return real_io_open(file, mode, *args, **kwargs)

    def guarded_path_open(self, mode="r", *args, **kwargs):
        if _opens_for_write(mode) and _under_persist(self):
            raise refuse("open for writing", self)
        return real_path_open(self, mode, *args, **kwargs)

    def guarded_write_text(self, *args, **kwargs):
        if _under_persist(self):
            raise refuse("write", self)
        return real_write_text(self, *args, **kwargs)

    def guarded_write_bytes(self, *args, **kwargs):
        if _under_persist(self):
            raise refuse("write", self)
        return real_write_bytes(self, *args, **kwargs)

    def guarded_mkdir(self, *args, **kwargs):
        if _under_persist(self):
            raise refuse("make directory", self)
        return real_mkdir(self, *args, **kwargs)

    def guarded_os_mkdir(path, *args, **kwargs):
        if _under_persist(path):
            raise refuse("make directory", path)
        return real_os_mkdir(path, *args, **kwargs)

    def guarded_makedirs(name, *args, **kwargs):
        if _under_persist(name):
            raise refuse("make directories", name)
        return real_makedirs(name, *args, **kwargs)

    def guarded_os_open(path, flags, *args, **kwargs):
        if flags & write_flags and _under_persist(path):
            raise refuse("open for writing", path)
        return real_os_open(path, flags, *args, **kwargs)

    def guarded_touch(self, *args, **kwargs):
        if _under_persist(self):
            raise refuse("touch", self)
        return real_touch(self, *args, **kwargs)

    def guarded_sqlite_connect(database, *args, **kwargs):
        if _under_persist(database):
            raise refuse("connect (creating) sqlite database", database)
        return real_sqlite_connect(database, *args, **kwargs)

    with (
        patch.object(os, "open", guarded_os_open),
        patch.object(Path, "touch", guarded_touch),
        patch.object(sqlite3, "connect", guarded_sqlite_connect),
        patch.object(builtins, "open", guarded_open),
        patch.object(io, "open", guarded_io_open),
        patch.object(Path, "open", guarded_path_open),
        patch.object(Path, "write_text", guarded_write_text),
        patch.object(Path, "write_bytes", guarded_write_bytes),
        patch.object(Path, "mkdir", guarded_mkdir),
        patch.object(os, "mkdir", guarded_os_mkdir),
        patch.object(os, "makedirs", guarded_makedirs),
    ):
        yield violations


@pytest.fixture(autouse=True)
def _block_persist_writes(request):
    """No test may create a file or directory under the host's real /persist.

    This is the structural form of bead ``my-podcasts-9p3.12``: a test that
    leaves a default path (the script archive, a cache or manifest dir) pointing
    at /persist passes on a dev box and pollutes -- or fails on -- a host that
    differs. Opt out with ``@pytest.mark.allow_persist`` (unused today).
    """
    if request.node.get_closest_marker("allow_persist"):
        yield []
        return
    with persist_write_guard() as violations:
        yield violations
    if violations:
        pytest.fail(
            f"{len(violations)} write(s) under {_PERSIST}; first: {violations[0]}",
            pytrace=False,
        )


@pytest.fixture(autouse=True)
def _reset_bounded_alert_worker():
    """``alerts.send_alert_bounded`` runs on one module-level daemon worker.

    Stop it after every test so a worker still holding a test's fake sender (or
    a queue full of its jobs) can never delay or drop the next test's alert.
    A test that blocks the sender releases it first, in its own ``finally``.
    """
    yield
    from pipeline import alerts

    worker = alerts._alert_worker
    alerts._stop_alert_worker(timeout=2.0)
    if worker is not None and worker.is_alive():
        # Its state was reset, so the next test would run beside this stuck
        # worker (two workers): fail loudly instead of leaving that behind.
        pytest.fail(
            "bounded-alert worker did not stop within 2s: a test left its "
            "sender blocked (release it in a finally before the test ends)"
        )


@pytest.fixture(autouse=True)
def _reset_gemini_quota_latch(monkeypatch):
    """``gemini_quota`` remembers when it last alerted (a 6 h suppression).

    Module state would otherwise leak from one test's quota failure into the
    next test's "first alert is sent" expectation.
    """
    monkeypatch.setattr("pipeline.gemini_quota._alerted_at", None)
    monkeypatch.setattr("pipeline.gemini_quota._alerted_code", None)


@pytest.fixture(autouse=True)
def _isolate_script_archive(tmp_path, monkeypatch):
    """``publish_script`` archives its inputs under ``SCRIPT_ARCHIVE_ROOT``.

    In production that is /persist/my-podcasts/scripts. Redirect it for every
    test so none depends on (or writes to) the host's real archive. A test that
    asserts on the archive patches the constant itself; that patch nests inside
    this one and wins.
    """
    monkeypatch.setattr(
        "pipeline.script_processor.SCRIPT_ARCHIVE_ROOT", tmp_path / "scripts"
    )


def _install_fake_render(monkeypatch) -> tuple[list[dict], list[str]]:
    """Stub ``pipeline.tts.render_episode``; return (calls, texts).

    Each call records ``text``, ``config`` and the keyword args, and writes a
    small fake mp3 to ``out_mp3`` so callers can stat/upload it. Call sites
    must invoke ``tts.render_episode`` through the ``pipeline.tts`` module
    attribute for this patch to reach them.
    """
    from pipeline.tts import RenderResult

    calls: list[dict] = []
    texts: list[str] = []

    def fake(text, config, out_mp3, **kwargs):
        calls.append({"text": text, "config": config, "out_mp3": out_mp3, **kwargs})
        texts.append(text)
        Path(out_mp3).write_bytes(b"\xff\xfb\x90\x00" * 100)
        return RenderResult(
            provider=config.primary.provider,
            config=config,
            rendered=config.primary,
            cached=False,
            chunks=1,
            manifest_path=None,
        )

    monkeypatch.setattr("pipeline.tts.render_episode", fake)
    return calls, texts


@pytest.fixture
def fake_tts_render(monkeypatch) -> list[dict]:
    """Stub the renderer; return the list of recorded calls.

    Does not stub ``ffprobe``: tests that need a duration patch
    ``subprocess.run`` themselves. Use this *or* ``captured_tts_input``,
    never both.
    """
    calls, _ = _install_fake_render(monkeypatch)
    return calls


@pytest.fixture
def captured_tts_input(monkeypatch) -> list[str]:
    """Stub the renderer and ``ffprobe`` (60 s); return texts handed to TTS.

    Shared by every test that asserts on the exact text handed to TTS (the
    title-prelude tests in ``test_processor_prelude.py`` and
    ``test_blog_poller.py``). The capture is at the ``render_episode``
    boundary, so it sees exactly what the renderer would have been given.

    Deliberately does *not* patch feed regeneration or R2 upload -- callers
    differ on which module they import ``regenerate_and_upload_feed`` into
    and whether they need it patched at all, so that stays call-site-local.
    """
    _, texts = _install_fake_render(monkeypatch)

    def fake_subprocess_run(cmd, **kwargs):
        if cmd[0] == "ffprobe":
            return subprocess.CompletedProcess(cmd, 0, stdout="60.0\n")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake_subprocess_run)
    return texts


@pytest.fixture(autouse=True)
def _guard_violations():
    """Every refusal a ``_block_real_*`` guard makes, failed at teardown.

    A guard raises ``AssertionError`` at the call site, but plenty of production
    code catches ``Exception`` on purpose (``send_alert``, the article fetch, the
    Gemini phase's ``child_error`` path) and so would turn a real-API attempt
    into a green test. Recording the refusal here makes that impossible: the
    test fails at teardown whatever the code under test did with the exception.
    A test that *means* to provoke a refusal asserts on this list and clears it.
    """
    violations: list[str] = []
    yield violations
    if violations:
        pytest.fail(
            f"{len(violations)} guarded call(s) made by the test; "
            f"first: {violations[0]}",
            pytrace=False,
        )


def _refusal(violations: list[str], message: str):
    """A callable that records ``message`` in ``violations`` and raises it."""

    def refuse(*args, **kwargs):
        violations.append(message)
        raise AssertionError(message)

    return refuse


@pytest.fixture(autouse=True)
def _block_real_telegram_posts(request, _guard_violations):
    """Make "no test posts to production Telegram" a structural guarantee.

    ``PIGEON_DAEMON_URL`` defaults to ``http://127.0.0.1:4731`` (``pigeon.py``),
    and the pigeon daemon is genuinely listening on this host - so an unpatched
    ``send_alert`` in a test does not fail, it posts to the real Telegram
    channel. Today every alerting path in the suite is patched, but that is a
    property maintained by hand: any future test that leaves a stale daily job
    row in place would reach the real audit, send a real alert, and still pass
    green. This fixture removes that whole failure mode by severing the
    transport underneath.

    ``send_alert`` swallows every exception by design, so blocking here is safe
    for callers that do not patch it - they observe a ``False`` return, exactly
    as they would when the daemon is down.

    ``test_alerts.py`` patches this same target
    itself to exercise the transport; its patches nest inside this one and
    take precedence, so they are unaffected.
    """
    if request.node.get_closest_marker("allow_network"):
        yield
        return
    with patch(
        "pipeline.alerts.requests.post",
        side_effect=_refusal(
            _guard_violations,
            "Test attempted a real pigeon/Telegram POST. Patch "
            "pipeline.alerts.send_alert (or requests.post) in your test.",
        ),
    ):
        yield


class _GuardedRequests:
    """Stand-in for the ``requests`` module as ``pipeline.llm_client`` sees it.

    ``post`` is the guard; every other attribute (``RequestException``,
    ``Response``, ...) is the real module's.
    """

    def __init__(self, post):
        self.post = post

    def __getattr__(self, name):
        return getattr(requests, name)


@pytest.fixture(autouse=True)
def _block_real_model_calls(request, _guard_violations):
    """No test may make a real model call through ``pipeline.llm_client``.

    ``llm_client`` posts to the live TeamClaude proxy (``127.0.0.1:3457``), which
    answers on this host with no key in the test env, so an unpatched writer
    test would spend real Opus tokens and might even pass.

    The other HTTP guards patch the *shared* ``requests`` module (``pipeline.alerts.requests``
    is ``requests``), so they cover each other's calls by accident and name the
    wrong culprit. This guard instead replaces the ``requests`` name inside
    ``llm_client`` only, so its refusal names the model call and does not
    depend on any other guard. Tests that exercise the client patch
    ``pipeline.llm_client.requests.post`` (that sets ``post`` on this stand-in,
    scoped to ``llm_client``) or ``pipeline.llm_client.complete``; both win
    over the refusal. Do not ``monkeypatch.setattr(llm_client, "requests", X)``:
    ``monkeypatch`` is torn down after this guard, so its undo would put the
    stale stand-in back for the rest of the session (still a refusal, but a
    leak). Patch ``requests.post`` on it instead.
    """
    if request.node.get_closest_marker("allow_network"):
        yield
        return
    guarded = _GuardedRequests(
        _refusal(
            _guard_violations,
            "Test attempted a real model call (pipeline.llm_client -> "
            "TeamClaude proxy; real Opus spend). Patch pipeline.llm_client.complete "
            "or pipeline.llm_client.requests.post in your test.",
        )
    )
    with patch("pipeline.llm_client.requests", guarded):
        yield


@pytest.fixture(autouse=True)
def _block_real_article_fetches(request, _guard_violations):
    """No test may fetch a real article over HTTP.

    ``fp_collector`` fetches article bodies during collection. Its fetch helper
    swallows every exception and returns "" (the degrade-to-excerpt path), so an
    unpatched fetch in a test does not fail — it makes a real outbound request to
    whatever hostname the fixture invented, and the test still passes green.
    Severing the transport makes that impossible rather than merely discouraged.

    Tests that exercise fetching patch ``pipeline.fp_collector._extract_article_text``,
    which sits above this and takes precedence.
    """
    if request.node.get_closest_marker("allow_network"):
        yield
        return
    with patch(
        "pipeline.fp_collector.requests.get",
        side_effect=_refusal(
            _guard_violations,
            "A test made a real HTTP GET (outbound) through pipeline's requests "
            "module. Patch the fetch helper your code path uses (e.g. "
            "pipeline.fp_collector._extract_article_text).",
        ),
    ):
        yield


@pytest.fixture(autouse=True)
def _block_real_openai_tts(request, _guard_violations):
    """No test may build a real OpenAI client (a real TTS call costs money).

    Tests exercising the provider patch ``pipeline.tts.providers._make_openai_client``
    themselves; their patch nests inside this one and wins.
    """
    if request.node.get_closest_marker("allow_network"):
        yield
        return

    refuse = _refusal(
        _guard_violations,
        "A test tried to build a real OpenAI client. Patch "
        "pipeline.tts.providers._make_openai_client or pipeline.tts.render_episode.",
    )
    with patch("pipeline.tts.providers._make_openai_client", refuse):
        yield


@pytest.fixture(autouse=True)
def _block_real_gemini_tts(request, _guard_violations):
    """No test may build a real Gemini TTS HTTP session (a real call costs money).

    Tests inject a fake via
    ``monkeypatch.setattr(providers, "_make_gemini_session", lambda: fake)``;
    their patch nests inside this one and wins.
    """
    if request.node.get_closest_marker("allow_network"):
        yield
        return

    refuse = _refusal(
        _guard_violations,
        "A test tried to build a real Gemini TTS session. Patch "
        "pipeline.tts.providers._make_gemini_session.",
    )
    with patch("pipeline.tts.providers._make_gemini_session", refuse):
        yield


@pytest.fixture(autouse=True)
def _block_real_gemini_asr(request, _guard_violations):
    """No test may build a real Gemini client for TTS verification (costs money).

    Tests patch ``pipeline.tts.asr._make_genai_client`` themselves; their patch
    nests inside this one and wins.
    """
    if request.node.get_closest_marker("allow_network"):
        yield
        return

    refuse = _refusal(
        _guard_violations,
        "A test tried to build a real Gemini ASR client. Patch "
        "pipeline.tts.asr._make_genai_client or pass a fake transcriber.",
    )
    with patch("pipeline.tts.asr._make_genai_client", refuse):
        yield


@pytest.fixture(autouse=True)
def _isolate_tts_state_dirs(tmp_path, monkeypatch):
    """No test may write TTS manifests or cache entries under /persist.

    ``render_episode`` resolves its default dirs at call time, so patching the
    module constants is enough to redirect every caller that omits the kwargs.
    """
    monkeypatch.setattr(
        "pipeline.tts.manifest.DEFAULT_MANIFEST_DIR", tmp_path / "tts-renders"
    )
    monkeypatch.setattr("pipeline.tts.cache.DEFAULT_CACHE_DIR", tmp_path / "tts-cache")


@pytest.fixture(autouse=True)
def _isolate_state_db(tmp_path, monkeypatch):
    """``_default_state_db_path`` (``pipeline.__main__``) falls back to /persist."""
    monkeypatch.setenv("MY_PODCASTS_STATE_DB", str(tmp_path / "state.sqlite3"))


_API_KEY_VARS = (
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GOOGLE_GENERATIVE_AI_API_KEY",
    "OPENAI_API_KEY",
)


@pytest.fixture(autouse=True)
def _no_api_keys(monkeypatch):
    """No test, nor any child it spawns, holds an API key.

    Two failures this prevents, both seen on this suite:

    - On a developer box the real ``GEMINI_API_KEY`` is exported, so a test that
      reaches a Gemini helper without stubbing it makes a real, billable call.
    - A *dummy* key is worse than none: code that early-exits on a missing key
      (``freshness``, ``source_cache``) stops early on a host with no key but
      proceeds to a real request with a dummy one, so the suite's behaviour
      would differ between a laptop and CI.

    Deleting them makes "no key" the one state every host shares. A test that
    needs a key sets its own (``monkeypatch.setenv``); its setenv wins. The
    spawned child of the Gemini-phase tests gets a dummy from ``deny_network``.
    """
    for var in _API_KEY_VARS:
        monkeypatch.delenv(var, raising=False)


def _loopback_client(kwargs: dict) -> bool:
    """Is this ``genai.Client(...)`` aimed at a local test server?"""
    options = kwargs.get("http_options")
    base = getattr(options, "base_url", None) or (
        options.get("base_url") if isinstance(options, dict) else None
    )
    if not isinstance(base, str):
        return False
    from urllib.parse import urlsplit

    return urlsplit(base).hostname in ("127.0.0.1", "localhost", "::1")


@pytest.fixture(autouse=True)
def _block_real_genai_clients(request, _guard_violations):
    """No test may construct a real ``google.genai.Client`` (every call is billable).

    Six pipeline modules build one inline (``freshness``, ``source_cache``,
    ``fp_editor``, ``things_happen_editor``, ``blog_poller``, ``tts.asr``), each
    inside a ``try/except Exception`` that degrades quietly -- which is how the
    suite came to make ~80 real HTTPS calls to Google per run without a single
    failure. Patched at ``google.genai.Client`` itself, so every module is
    covered, and recorded so a swallowed refusal still fails the test.

    A client aimed at a loopback ``base_url`` (the local ASR test server) is let
    through. Tests that stub the client themselves (``patch("...genai.Client")``)
    nest inside this and win.
    """
    if request.node.get_closest_marker("allow_network"):
        yield
        return
    from google import genai

    real = genai.Client
    refuse = _refusal(
        _guard_violations,
        "A test tried to build a real google.genai Client (a billable call). "
        "Stub the Gemini-calling helper of the code under test, or patch "
        "<module>.genai.Client.",
    )

    def guarded(*args, **kwargs):
        if _loopback_client(kwargs):
            return real(*args, **kwargs)
        return refuse(*args, **kwargs)

    with patch.object(genai, "Client", guarded):
        yield
