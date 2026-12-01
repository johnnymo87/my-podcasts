"""The Substack audience/paywall gate (``pipeline.email_gate``).

Fixtures are synthetic: the repo is public, so no paid post text is committed.
Their header and marker shapes are copied from real ACX/Silver/ChinaTalk emails
(folded ``X-Mailgun-Variables``, the ``Paywall`` preview block, the
``PaywallToDOM`` component inside a full paid email).
"""

from __future__ import annotations

import json

import pytest

from pipeline.email_gate import (
    GateRules,
    gate_email,
    has_paywall_preview,
    mailgun_variables,
)


ACX_RULES = GateRules(
    require_audience=frozenset({"only_paid", "founding"}),
    refuse_paywall_preview=True,
    min_words=200,
    skip_title_pattern=r"^(Hidden )?Open Thread",
)
PREVIEW_ONLY = GateRules(refuse_paywall_preview=True)


def _vars(**over: str) -> str:
    v = {
        "category": "post",
        "post_audience": "only_paid",
        "post_id": "1",
        "post_type": "newsletter",
        "publication_id": "89120",
        "subdomain": "astralcodexten",
    }
    v.update(over)
    return json.dumps(v)


def _email(
    *,
    variables: str | None,
    html: str = "<p>body</p>",
    subject: str = "Six Slightly Skew Boogeymen",
    fold: bool = False,
) -> bytes:
    headers = [
        "From: Astral Codex Ten <astralcodexten@substack.com>",
        f"Subject: {subject}",
        "Date: Thu, 16 Jul 2026 12:00:00 +0000",
        "MIME-Version: 1.0",
        'Content-Type: text/html; charset="UTF-8"',
    ]
    if variables is not None:
        if fold:
            # Real emails fold the long JSON header across lines.
            mid = len(variables) // 2
            cut = variables.index(" ", mid)
            variables = variables[:cut] + "\r\n " + variables[cut + 1 :]
        headers.append(f"X-Mailgun-Variables: {variables}")
    return ("\r\n".join(headers) + "\r\n\r\n" + html).encode()


WORDS = " ".join(["word"] * 250)


def test_full_paid_essay_passes() -> None:
    raw = _email(variables=_vars(), html=f"<p>{WORDS}</p>")
    assert (
        gate_email(
            raw, subject="Six Slightly Skew Boogeymen", body=WORDS, rules=ACX_RULES
        )
        is None
    )


def test_folded_header_parses() -> None:
    raw = _email(variables=_vars(), fold=True)
    assert mailgun_variables(raw)["post_audience"] == "only_paid"


def test_founding_audience_passes() -> None:
    raw = _email(variables=_vars(post_audience="founding"))
    assert gate_email(raw, subject="x", body=WORDS, rules=ACX_RULES) is None


@pytest.mark.parametrize("audience", ["everyone", "only_subscribers"])
def test_free_audiences_are_skipped(audience: str) -> None:
    raw = _email(variables=_vars(post_audience=audience))
    skip = gate_email(raw, subject="x", body=WORDS, rules=ACX_RULES)
    assert skip is not None
    assert skip.reason == f"audience={audience}"
    assert not skip.alert


@pytest.mark.parametrize(
    "field,value", [("category", "comment"), ("post_type", "podcast")]
)
def test_non_post_and_non_newsletter_are_skipped(field: str, value: str) -> None:
    raw = _email(variables=_vars(**{field: value}))
    skip = gate_email(raw, subject="x", body=WORDS, rules=ACX_RULES)
    assert skip is not None and skip.reason == f"{field}={value}" and not skip.alert


@pytest.mark.parametrize("variables", [None, "{not json", '["a list"]', ""])
def test_missing_or_unparseable_header_skips_and_alerts(variables) -> None:
    raw = _email(variables=variables)
    skip = gate_email(raw, subject="x", body=WORDS, rules=ACX_RULES)
    assert skip is not None
    assert skip.alert
    assert "X-Mailgun-Variables" in skip.reason


def test_paywall_preview_is_skipped() -> None:
    html = (
        f"<p>{WORDS}</p>"
        '<div class="paywall" data-component-name="Paywall"><p>Keep reading</p></div>'
    )
    raw = _email(variables=_vars(), html=html)
    assert has_paywall_preview(raw)
    skip = gate_email(raw, subject="x", body=WORDS, rules=ACX_RULES)
    assert skip is not None and skip.reason == "paywall preview" and not skip.alert


def test_paywall_to_dom_component_is_not_a_preview() -> None:
    """ "My Antichrist Lecture" is a full 4,912-word paid email whose HTML carries
    data-component-name="PaywallToDOM". Only the exact marker (closing quote
    included) means a truncated preview; a prefix match would refuse it."""
    html = f'<p>{WORDS}</p><div data-component-name="PaywallToDOM"></div><p>more</p>'
    raw = _email(variables=_vars(), html=html)
    assert not has_paywall_preview(raw)
    assert (
        gate_email(raw, subject="My Antichrist Lecture", body=WORDS, rules=ACX_RULES)
        is None
    )


def test_short_body_is_skipped() -> None:
    raw = _email(variables=_vars())
    body = " ".join(["word"] * 20)
    skip = gate_email(raw, subject="Six", body=body, rules=ACX_RULES)
    assert skip is not None and skip.reason == "body 20 words < 200" and not skip.alert


@pytest.mark.parametrize(
    "subject", ["Open Thread 462", "Hidden Open Thread 444.5", "Open Thread 396.5"]
)
def test_open_thread_titles_are_skipped(subject: str) -> None:
    raw = _email(variables=_vars(), subject=subject)
    skip = gate_email(raw, subject=subject, body=WORDS, rules=ACX_RULES)
    assert skip is not None and skip.reason == "title matches skip pattern"


def test_preview_only_rules_ignore_audience_and_header() -> None:
    """silver/chinatalk (J3): only the paywall half; a free post or an email
    without the Mailgun header still publishes."""
    raw = _email(variables=None)
    assert gate_email(raw, subject="x", body="short", rules=PREVIEW_ONLY) is None
    raw = _email(variables=_vars(post_audience="everyone"))
    assert gate_email(raw, subject="x", body="short", rules=PREVIEW_ONLY) is None
    raw = _email(variables=None, html='<div data-component-name="Paywall"></div>')
    skip = gate_email(raw, subject="x", body="short", rules=PREVIEW_ONLY)
    assert skip is not None and skip.reason == "paywall preview"


def test_no_rules_never_skips() -> None:
    raw = _email(variables=None, html='<div data-component-name="Paywall"></div>')
    assert gate_email(raw, subject="Open Thread 1", body="", rules=GateRules()) is None


def test_body_none_skips_only_the_word_floor() -> None:
    raw = _email(variables=_vars())
    assert gate_email(raw, subject="x", body=None, rules=ACX_RULES) is None
    raw = _email(variables=_vars(post_audience="everyone"))
    assert gate_email(raw, subject="x", body=None, rules=ACX_RULES).reason == (
        "audience=everyone"
    )
