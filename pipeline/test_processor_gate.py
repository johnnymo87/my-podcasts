"""The email path applies each preset's audience/paywall gate before any paid work.

Synthetic emails (the repo is public; no paid post text is committed), shaped
like real Substack post emails: multipart, a text/plain part the Substack
adapter reads, a quoted-printable HTML part (so the Paywall marker is only
visible after decoding), and a folded X-Mailgun-Variables header.
"""

from __future__ import annotations

import json
import quopri
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner

from pipeline import processor
from pipeline.__main__ import cli
from pipeline.db import StateStore
from pipeline.processor import ProcessResult, SkippedEmail, process_email_bytes


ESSAY = " ".join(
    "The Grimmmeluch is an eight-foot-tall skeletal wolf-creature that feeds on "
    "fear and is repulsed by it.".split()
    * 20
)


def _substack_email(
    *,
    sender: str = "Astral Codex Ten <astralcodexten@substack.com>",
    subject: str = "Six Slightly Skew Boogeymen",
    variables: dict | None = None,
    text: str = ESSAY,
    html_extra: str = "",
    domain: str = "astralcodexten.com",
) -> bytes:
    if variables is None:
        variables = {
            "category": "post",
            "post_audience": "only_paid",
            "post_id": "1",
            "post_type": "newsletter",
            "publication_id": "89120",
        }
    header = json.dumps(variables)
    cut = header.index(" ", len(header) // 2)
    folded = header[:cut] + "\r\n " + header[cut + 1 :]
    html = f"<html><body><p>{text}</p>{html_extra}</body></html>"
    qp_html = quopri.encodestring(html.encode()).decode()
    return (
        f"From: {sender}\r\n"
        f"Subject: {subject}\r\n"
        "Date: Thu, 16 Jul 2026 12:00:00 +0000\r\n"
        f"List-Post: <https://www.{domain}/p/six-slightly-skew-boogeymen>\r\n"
        f"X-Mailgun-Variables: {folded}\r\n"
        "MIME-Version: 1.0\r\n"
        'Content-Type: multipart/alternative; boundary="b"\r\n'
        "\r\n"
        "--b\r\n"
        'Content-Type: text/plain; charset="utf-8"\r\n'
        "\r\n"
        f"{text}\r\n"
        "--b\r\n"
        'Content-Type: text/html; charset="utf-8"\r\n'
        "Content-Transfer-Encoding: quoted-printable\r\n"
        "\r\n"
        f"{qp_html}\r\n"
        "--b--\r\n"
    ).encode()


@pytest.fixture
def store(tmp_path: Path):
    s = StateStore(tmp_path / "state.sqlite3")
    yield s
    s.close()


@pytest.fixture(autouse=True)
def _no_feed(monkeypatch):
    monkeypatch.setattr(
        "pipeline.processor.regenerate_and_upload_feed", lambda store, r2: None
    )


@pytest.fixture
def alerts(monkeypatch) -> list[tuple[str, str]]:
    sent: list[tuple[str, str]] = []

    def fake(text, severity="info", **kw):
        sent.append((text, severity))
        return True

    monkeypatch.setattr(processor, "send_alert_bounded", fake)
    return sent


def _run(
    raw: bytes, route_tag: str, store: StateStore, tmp_path: Path, key="raw/x.eml"
):
    return process_email_bytes(
        raw_email=raw,
        source_r2_key=key,
        route_tag=route_tag,
        store=store,
        r2_client=MagicMock(),
        levine_cache_dir=tmp_path / "levine-cache",
    )


def test_full_paid_acx_essay_publishes_to_the_acx_feed(
    tmp_path, store, captured_tts_input, alerts
) -> None:
    result = _run(_substack_email(), "acx", store, tmp_path)
    assert isinstance(result, ProcessResult)
    assert result.feed_slug == "acx"
    assert result.title == "2026-07-16 - Astral Codex Ten - Six Slightly Skew Boogeymen"
    assert result.source_url == (
        "https://www.astralcodexten.com/p/six-slightly-skew-boogeymen"
    )
    assert len(captured_tts_input) == 1
    [episode] = store.list_episodes(feed_slug="acx")
    assert episode.preset_name == "Astral Codex Ten"
    assert alerts == []


def test_acx_full_email_with_paywall_to_dom_publishes(
    tmp_path, store, captured_tts_input
) -> None:
    """ "My Antichrist Lecture": a full paid email carrying PaywallToDOM."""
    raw = _substack_email(
        subject="My Antichrist Lecture",
        html_extra='<div data-component-name="PaywallToDOM"></div>',
    )
    assert isinstance(_run(raw, "acx", store, tmp_path), ProcessResult)
    assert len(captured_tts_input) == 1


@pytest.mark.parametrize(
    "kwargs,reason",
    [
        (
            {
                "variables": {
                    "category": "post",
                    "post_type": "newsletter",
                    "post_audience": "everyone",
                }
            },
            "audience=everyone",
        ),
        ({"subject": "Hidden Open Thread 444.5"}, "title matches skip pattern"),
        ({"text": "Hidden open thread, paid subscribers only."}, "body 6 words < 200"),
        (
            {"html_extra": '<div data-component-name="Paywall">Keep reading</div>'},
            "paywall preview",
        ),
    ],
)
def test_acx_expected_skips_publish_nothing_and_do_not_alert(
    tmp_path, store, captured_tts_input, alerts, kwargs, reason
) -> None:
    r2 = MagicMock()
    result = process_email_bytes(
        raw_email=_substack_email(**kwargs),
        source_r2_key="raw/skip.eml",
        route_tag="acx",
        store=store,
        r2_client=r2,
        levine_cache_dir=tmp_path / "levine-cache",
    )
    assert isinstance(result, SkippedEmail)
    assert result.reason == reason
    assert captured_tts_input == []
    r2.upload_file.assert_not_called()
    assert store.list_episodes(feed_slug="acx") == []
    # Never redelivered: the consumer acks processed keys without re-running.
    assert store.is_processed("raw/skip.eml")
    assert alerts == []


def test_acx_missing_header_skips_once_with_an_alert(
    tmp_path, store, captured_tts_input, alerts
) -> None:
    raw = _substack_email().replace(b"X-Mailgun-Variables:", b"X-Other:")
    result = _run(raw, "acx", store, tmp_path, key="raw/nohdr.eml")
    assert isinstance(result, SkippedEmail)
    assert "X-Mailgun-Variables" in result.reason
    assert captured_tts_input == []
    assert store.is_processed("raw/nohdr.eml")
    [(text, severity)] = alerts
    assert severity == "warning"
    assert "acx" in text and "raw/nohdr.eml" in text


@pytest.mark.parametrize(
    "route_tag,sender,domain",
    [
        ("silver", "Nate Silver <natesilver@substack.com>", "natesilver.net"),
        ("chinatalk", "ChinaTalk <chinatalk@substack.com>", "chinatalk.media"),
    ],
)
def test_silver_and_chinatalk_refuse_paywall_previews(
    tmp_path, store, captured_tts_input, alerts, route_tag, sender, domain
) -> None:
    """J3: the paywall half of the gate is on for silver and chinatalk."""
    raw = _substack_email(
        sender=sender,
        domain=domain,
        html_extra='<div data-component-name="Paywall"></div>',
    )
    result = _run(raw, route_tag, store, tmp_path)
    assert isinstance(result, SkippedEmail) and result.reason == "paywall preview"
    assert captured_tts_input == []
    assert alerts == []


@pytest.mark.parametrize("route_tag", ["silver", "chinatalk"])
def test_silver_and_chinatalk_still_publish_free_and_short_posts(
    tmp_path, store, captured_tts_input, route_tag
) -> None:
    """Only the paywall half: no audience, word-floor or header requirement."""
    raw = _substack_email(
        variables={"category": "post", "post_audience": "everyone"},
        text="A short free note.",
    )
    assert isinstance(_run(raw, route_tag, store, tmp_path), ProcessResult)
    raw = _substack_email(text="No header at all.").replace(
        b"X-Mailgun-Variables:", b"X-Other:"
    )
    assert isinstance(
        _run(raw, route_tag, store, tmp_path, key="raw/y.eml"), ProcessResult
    )


def test_yglesias_is_ungated(tmp_path, store, captured_tts_input) -> None:
    raw = _substack_email(
        sender="Matthew Yglesias <matthewyglesias@substack.com>",
        domain="slowboring.com",
        html_extra='<div data-component-name="Paywall"></div>',
    )
    assert isinstance(_run(raw, "yglesias", store, tmp_path), ProcessResult)


def test_process_cli_exits_nonzero_on_a_skip(tmp_path, monkeypatch, alerts) -> None:
    eml = tmp_path / "open-thread.eml"
    eml.write_bytes(_substack_email(subject="Open Thread 462"))
    monkeypatch.setenv("MY_PODCASTS_STATE_DB", str(tmp_path / "cli.sqlite3"))
    monkeypatch.setattr("pipeline.__main__.R2Client", MagicMock)
    result = CliRunner().invoke(
        cli, ["process", "--input-file", str(eml), "--route-tag", "acx"]
    )
    assert result.exit_code == 1
    assert "Skipped (acx): title matches skip pattern: Open Thread 462" in result.output


def test_acx_strips_the_related_links_line(tmp_path, store, captured_tts_input) -> None:
    """Gemini skipped ACX's opening "[RELATED: ...]" link line in 2/2 auditions."""
    text = (
        "[RELATED: List Of Fictional Drugs Banned By The FDA, More Fictional Drugs]\n"
        + ESSAY
    )
    assert isinstance(
        _run(_substack_email(text=text), "acx", store, tmp_path), ProcessResult
    )
    [tts_text] = captured_tts_input
    assert "RELATED" not in tts_text
    assert tts_text == f"Astral Codex Ten: Six Slightly Skew Boogeymen.\n\n{ESSAY}"


def test_acx_keeps_other_brackets(tmp_path, store, captured_tts_input) -> None:
    text = ESSAY + "\nHe said [the Beast] was coming […]."
    _run(_substack_email(text=text), "acx", store, tmp_path)
    assert captured_tts_input[0].endswith("He said [the Beast] was coming […].")


def test_free_acx_post_is_refused_before_the_body_parser(
    tmp_path, store, captured_tts_input, monkeypatch
) -> None:
    """Most ACX mail is free; it must never reach EmailProcessor.parse, which
    raises on some bodies (and a raise means endless redelivery)."""

    def boom(self):
        raise AssertionError("parser must not run for a header-refused email")

    monkeypatch.setattr(processor.EmailProcessor, "parse", boom)
    raw = _substack_email(
        variables={
            "category": "post",
            "post_type": "newsletter",
            "post_audience": "everyone",
        }
    )
    result = _run(raw, "acx", store, tmp_path, key="raw/free.eml")
    assert isinstance(result, SkippedEmail) and result.reason == "audience=everyone"
    assert result.subject == "Six Slightly Skew Boogeymen"
    assert store.is_processed("raw/free.eml")
