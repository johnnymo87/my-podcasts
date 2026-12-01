from __future__ import annotations

from dataclasses import dataclass, field

from pipeline.email_gate import GateRules


# J3 (2026-12-01): refuse truncated free-tier previews of paid posts. Silver and
# ChinaTalk had shipped ~16 such previews (e.g. "ChinaTalk - Xizus", 5 s).
_PREVIEW_ONLY = GateRules(refuse_paywall_preview=True)


@dataclass(frozen=True)
class NewsletterPreset:
    name: str
    route_tags: tuple[str, ...]
    category: str
    feed_slug: str
    # Audience/paywall gate applied by the email path before TTS; the default
    # never skips. See pipeline/email_gate.py.
    gate: GateRules = field(default_factory=GateRules)


PRESETS: tuple[NewsletterPreset, ...] = (
    NewsletterPreset(
        name="Matt Levine - Money Stuff",
        route_tags=("levine", "money-stuff", "moneystuff", "bloomberg"),
        category="Business",
        feed_slug="levine",
    ),
    NewsletterPreset(
        name="Yglesias Substack",
        route_tags=("yglesias", "slowboring", "substack-yglesias"),
        category="News",
        feed_slug="yglesias",
    ),
    NewsletterPreset(
        name="Nate Silver - Silver Bulletin",
        route_tags=("silver", "natesilver", "silverbulletin"),
        category="News",
        feed_slug="silver",
        gate=_PREVIEW_ONLY,
    ),
    NewsletterPreset(
        name="The Rundown",
        route_tags=("the-rundown",),
        category="News",
        feed_slug="the-rundown",
    ),
    NewsletterPreset(
        name="Foreign Policy Digest",
        route_tags=("fp-digest",),
        category="News",
        feed_slug="fp-digest",
    ),
    NewsletterPreset(
        name="Scott Aaronson - Shtetl-Optimized",
        route_tags=("aaronson", "shtetl-optimized"),
        category="Technology",
        feed_slug="aaronson",
    ),
    NewsletterPreset(
        name="ChinaTalk",
        route_tags=("chinatalk",),
        category="News",
        feed_slug="chinatalk",
        gate=_PREVIEW_ONLY,
    ),
    # Paid ACX posts only: the free ones already reach Jonathan as Scott's own
    # human-voiced podcast. Open-thread stubs are ~20-90 words; of 279 exported
    # ACX emails the shortest that passes is 275 words (design: reading-archive
    # 2026-12-01, D3).
    NewsletterPreset(
        name="Astral Codex Ten",
        route_tags=("acx", "astralcodexten"),
        category="Society & Culture",
        feed_slug="acx",
        gate=GateRules(
            require_audience=frozenset({"only_paid", "founding"}),
            refuse_paywall_preview=True,
            min_words=200,
            skip_title_pattern=r"^(Hidden )?Open Thread",
        ),
    ),
)


DEFAULT_PRESET = NewsletterPreset(
    name="General Newsletter",
    route_tags=(),
    category="News",
    feed_slug="general",
)


def resolve_preset(route_tag: str | None) -> NewsletterPreset:
    if not route_tag:
        return DEFAULT_PRESET
    normalized = route_tag.strip().lower()
    for preset in PRESETS:
        if normalized in preset.route_tags:
            return preset
    return DEFAULT_PRESET
