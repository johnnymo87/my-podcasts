from __future__ import annotations

import json
import os
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import format_datetime
from pathlib import Path
from typing import TYPE_CHECKING

from email_processor.api import EmailProcessor
from pipeline import tts
from pipeline.alerts import send_alert_bounded
from pipeline.db import Episode, StateStore
from pipeline.email_gate import email_subject, gate_email
from pipeline.feed import regenerate_and_upload_feed
from pipeline.presets import resolve_preset
from pipeline.source_adapters import get_source_adapter
from pipeline.things_happen_extractor import extract_things_happen
from pipeline.title_prelude import prepend_title
from pipeline.transcript_report import maybe_rewrite_transcript


if TYPE_CHECKING:
    from pipeline.r2 import R2Client


@dataclass(frozen=True)
class ProcessResult:
    r2_key: str
    title: str
    route_tag: str | None
    feed_slug: str
    category: str
    preset_name: str
    source_url: str | None
    size_bytes: int
    duration_seconds: int | None


@dataclass(frozen=True)
class SkippedEmail:
    """The preset's gate refused this email; nothing was rendered or published.

    The email is marked processed (so the queue acks it and a redelivery is a
    no-op) and its raw .eml stays in R2.
    """

    source_r2_key: str
    subject: str
    feed_slug: str
    reason: str


def _parse_duration_seconds(mp3_path: Path) -> int | None:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(mp3_path),
    ]
    try:
        result = subprocess.run(
            cmd, check=False, capture_output=True, text=True, timeout=60
        )
    except subprocess.TimeoutExpired:
        return None  # a hung probe means "duration unknown", not a failed publish
    if result.returncode != 0:
        return None
    try:
        return int(round(float(result.stdout.strip())))
    except ValueError:
        return None


def _cache_levine_links(
    *,
    raw_email_html: str,
    date_str: str,
    feed_slug: str,
    levine_cache_dir: Path,
) -> None:
    """If this is a Levine email, extract Things Happen links and cache to disk."""
    if feed_slug != "levine":
        return
    links = extract_things_happen(raw_email_html)
    if not links:
        return
    links_data = [
        {
            "link_text": link.link_text,
            "raw_url": link.raw_url,
            "headline_context": link.headline_context,
        }
        for link in links
    ]
    levine_cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = levine_cache_dir / f"{date_str}.json"
    cache_file.write_text(json.dumps(links_data), encoding="utf-8")


def process_email_bytes(
    *,
    raw_email: bytes,
    source_r2_key: str,
    route_tag: str | None,
    store: StateStore,
    r2_client: R2Client,
    levine_cache_dir: Path = Path("/persist/my-podcasts/levine-cache"),
) -> ProcessResult | SkippedEmail:
    # Header-only half of the gate first: most gated mail (free ACX posts,
    # open threads, previews) is refused without running the body parser,
    # which can raise and would then redeliver the email forever.
    preset = resolve_preset(route_tag)
    skip = gate_email(
        raw_email, subject=email_subject(raw_email), body=None, rules=preset.gate
    )
    if skip is not None:
        return _skip_email(
            store=store,
            source_r2_key=source_r2_key,
            subject=email_subject(raw_email),
            feed_slug=preset.feed_slug,
            reason=skip.reason,
            alert=skip.alert,
        )

    parsed = EmailProcessor(raw_email).parse()
    date_str = parsed["date"]
    subject_slug = parsed["subject"]
    subject_raw = parsed.get("subject_raw", "")
    body = parsed["body"]

    adapter = get_source_adapter(preset.feed_slug)
    # Raw env (None when unset): resolve_render_config owns defaults, and an
    # explicitly empty override is an error rather than "unset".
    render_config = tts.resolve_render_config(
        preset.feed_slug,
        voice_override=os.getenv("TTS_VOICE"),
        model_override=os.getenv("TTS_MODEL"),
    )

    episode_slug = f"{date_str}-{subject_slug}"
    episode_r2_key = f"episodes/{preset.feed_slug}/{episode_slug}.mp3"
    episode_title = adapter.format_title(
        date_str=date_str,
        subject_raw=subject_raw,
        subject_slug=subject_slug,
    )
    source_url = adapter.extract_source_url(
        raw_email=raw_email,
        date_str=date_str,
        subject_raw=subject_raw,
    )
    body = adapter.clean_body(raw_email=raw_email, body=body)

    # Before any paid work (transcript report, TTS): a free post on a paid-only
    # feed, a truncated paywall preview, an open-thread stub.
    skip = gate_email(raw_email, subject=subject_raw, body=body, rules=preset.gate)
    if skip is not None:
        return _skip_email(
            store=store,
            source_r2_key=source_r2_key,
            subject=subject_raw,
            feed_slug=preset.feed_slug,
            reason=skip.reason,
            alert=skip.alert,
        )

    # Some newsletters ship the verbatim transcript of a podcast conversation
    # as the email body -- 60-80 minutes of TTS. For a confirmed transcript on
    # a registered feed, rewrite it into a spoken briefing (a "Report:").
    body, episode_title = maybe_rewrite_transcript(
        body=body,
        title=episode_title,
        feed_slug=preset.feed_slug,
        subject_raw=subject_raw,
    )

    with tempfile.TemporaryDirectory(prefix="my-podcasts-") as tmp_dir:
        tmp = Path(tmp_dir)
        output_mp3 = tmp / f"{episode_slug}.mp3"
        # TTS input only -- never the archived body, so a retry cannot
        # prepend twice.
        body = prepend_title(episode_title, body)

        tts.render_episode(
            body,
            render_config,
            output_mp3,
            feed_slug=preset.feed_slug,
            episode_id=episode_slug,
        )

        r2_client.upload_file(output_mp3, episode_r2_key, content_type="audio/mpeg")
        size_bytes = output_mp3.stat().st_size
        duration_seconds = _parse_duration_seconds(output_mp3)

    episode = Episode(
        id=str(uuid.uuid4()),
        title=episode_title,
        slug=episode_slug,
        pub_date=format_datetime(datetime.now(tz=UTC)),
        r2_key=episode_r2_key,
        feed_slug=preset.feed_slug,
        category=preset.category,
        source_tag=route_tag,
        preset_name=preset.name,
        source_url=source_url,
        size_bytes=size_bytes,
        duration_seconds=duration_seconds,
    )
    store.insert_episode(episode)
    # Cache Things Happen links if this is a Levine email.
    try:
        raw_html = EmailProcessor(raw_email)._extract_html_part()
        _cache_levine_links(
            raw_email_html=raw_html,
            date_str=date_str,
            feed_slug=preset.feed_slug,
            levine_cache_dir=levine_cache_dir,
        )
    except Exception:
        pass  # Don't let Things Happen extraction failure block the main pipeline.
    store.mark_processed(source_r2_key)
    regenerate_and_upload_feed(store, r2_client)

    return ProcessResult(
        r2_key=episode_r2_key,
        title=episode.title,
        route_tag=route_tag,
        feed_slug=preset.feed_slug,
        category=preset.category,
        preset_name=preset.name,
        source_url=source_url,
        size_bytes=size_bytes,
        duration_seconds=duration_seconds,
    )


def _skip_email(
    *,
    store: StateStore,
    source_r2_key: str,
    subject: str,
    feed_slug: str,
    reason: str,
    alert: bool,
) -> SkippedEmail:
    # Marked processed first: the email path has no failure counter, so a skip
    # must never be redelivered (and never re-alert).
    store.mark_processed(source_r2_key)
    print(f"Skipped email {source_r2_key} ({feed_slug}, {subject!r}): {reason}")
    if alert:
        result = send_alert_bounded(
            f"Email skipped: {feed_slug} {subject!r} ({source_r2_key}): {reason}. "
            "Not retried; the raw email stays in R2.",
            "warning",
        )
        print(f"Skip alert result={result}")
    return SkippedEmail(
        source_r2_key=source_r2_key,
        subject=subject,
        feed_slug=feed_slug,
        reason=reason,
    )


def process_r2_email_key(
    key: str,
    route_tag: str | None,
    store: StateStore,
    r2_client: R2Client,
    levine_cache_dir: Path = Path("/persist/my-podcasts/levine-cache"),
) -> ProcessResult | SkippedEmail:
    raw = r2_client.get_object_bytes(key)
    return process_email_bytes(
        raw_email=raw,
        source_r2_key=key,
        route_tag=route_tag,
        store=store,
        r2_client=r2_client,
        levine_cache_dir=levine_cache_dir,
    )


def process_local_eml_file(
    path: Path,
    route_tag: str | None,
    store: StateStore,
    r2_client: R2Client,
) -> ProcessResult | SkippedEmail:
    raw = path.read_bytes()
    source_key = f"local/{path.name}"
    return process_email_bytes(
        raw_email=raw,
        source_r2_key=source_key,
        route_tag=route_tag,
        store=store,
        r2_client=r2_client,
    )
