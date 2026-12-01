"""Decide from a Substack email itself whether it may become an episode.

A leaf module (stdlib only, imports nothing from ``pipeline``), like
``article_resolver``. No network: everything comes from the email.

Every Substack post email carries ``X-Mailgun-Variables``, a JSON object with
``category``, ``post_type``, ``post_audience`` (``everyone``,
``only_subscribers``, ``only_paid``, ``founding``), ``post_id`` and
``publication_id``. A truncated free-tier preview of a paid post carries an
HTML block with ``data-component-name="Paywall"``; a full paid email does not
(replayed 2026-12-01: all 16 previews among 261 silver/chinatalk R2 emails
have it; none of the 279 exported ACX emails, all full posts, do).

The marker is matched **exactly, closing quote included**: the full paid ACX
email "My Antichrist Lecture" contains ``data-component-name="PaywallToDOM"``,
which a prefix match would refuse.

The same detector is vendored in reading-archive (``emails.PAYWALL_MARKER``);
keep the two in step.
"""

from __future__ import annotations

import email
import json
import re
from dataclasses import dataclass
from email.message import Message


PAYWALL_MARKER = 'data-component-name="Paywall"'


@dataclass(frozen=True)
class GateRules:
    """Per-preset gate. The default (all off) never skips anything."""

    # When set, the email must be a Substack newsletter post
    # (category=post, post_type=newsletter) whose post_audience is in this
    # set. A missing or unparseable X-Mailgun-Variables is then a skip that
    # alerts, because the gate cannot decide.
    require_audience: frozenset[str] | None = None
    refuse_paywall_preview: bool = False
    # Minimum words in the cleaned body (0 = no floor).
    min_words: int = 0
    # Regex matched (re.search, case-sensitive) against the subject.
    skip_title_pattern: str | None = None


@dataclass(frozen=True)
class GateSkip:
    reason: str
    # True when the skip is anomalous (header missing/unparseable) and an
    # operator should hear about it; expected skips (a free post, an open
    # thread, a preview) only log.
    alert: bool = False


def _message(raw_email: bytes | Message) -> Message:
    if isinstance(raw_email, Message):
        return raw_email
    return email.message_from_bytes(raw_email)


def mailgun_variables(raw_email: bytes | Message) -> dict | None:
    """The parsed ``X-Mailgun-Variables`` object, or None if absent/unparseable."""
    raw = _message(raw_email).get("X-Mailgun-Variables")
    if not raw:
        return None
    try:
        value = json.loads(re.sub(r"\s+", " ", str(raw)))
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _html_parts(msg: Message) -> list[str]:
    parts: list[str] = []
    for part in msg.walk():
        if part.get_content_type() != "text/html":
            continue
        payload = part.get_payload(decode=True)
        if isinstance(payload, bytes):
            parts.append(
                payload.decode(part.get_content_charset() or "utf-8", errors="replace")
            )
    return parts


def has_paywall_preview(raw_email: bytes | Message) -> bool:
    """True when any decoded HTML part carries the exact Paywall marker."""
    return any(PAYWALL_MARKER in html for html in _html_parts(_message(raw_email)))


def email_subject(raw_email: bytes | Message) -> str:
    """The decoded, whitespace-collapsed Subject header."""
    from email.header import decode_header, make_header

    raw = _message(raw_email).get("Subject", "")
    try:
        text = str(make_header(decode_header(str(raw))))
    except (ValueError, LookupError):
        text = str(raw)
    return re.sub(r"\s+", " ", text).strip()


def gate_email(
    raw_email: bytes | Message,
    *,
    subject: str,
    body: str | None,
    rules: GateRules,
) -> GateSkip | None:
    """None if the email may publish, else why not.

    ``body`` is the cleaned body (what TTS would read), so the word floor
    measures the episode, not the HTML. ``body=None`` runs every check except
    the word floor: the email path calls it that way before parsing, so a free
    post never reaches the body parser (which can raise), then again with the
    cleaned body.
    """
    msg = _message(raw_email)
    if rules.require_audience is not None:
        variables = mailgun_variables(msg)
        if variables is None:
            return GateSkip("missing or unparseable X-Mailgun-Variables", alert=True)
        for field, wanted in (("category", "post"), ("post_type", "newsletter")):
            if variables.get(field) != wanted:
                return GateSkip(f"{field}={variables.get(field)}")
        audience = variables.get("post_audience")
        if audience not in rules.require_audience:
            return GateSkip(f"audience={audience}")
    if rules.skip_title_pattern and re.search(
        rules.skip_title_pattern, subject.strip()
    ):
        return GateSkip("title matches skip pattern")
    if rules.refuse_paywall_preview and has_paywall_preview(msg):
        return GateSkip("paywall preview")
    if rules.min_words and body is not None:
        words = len(body.split())
        if words < rules.min_words:
            return GateSkip(f"body {words} words < {rules.min_words}")
    return None
