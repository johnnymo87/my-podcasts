"""Large-omission detector: align an ASR transcript against the script.

Changing normalization, alignment, or DEFAULT_THRESHOLDS changes verifier
policy: bump VERIFIER_VERSION (v2: the thresholds calibrated in T5; v3: the
recall floor padded to recall_min_tokens, bead my-podcasts-9p3.14; v4: currency
normalizes to the bare number, bead my-podcasts-9p3.15; v5: the comparison view,
bead my-podcasts-9p3.19, see ``_comparison_views``). The ASR
side (model, prompt, generation config) is covered by asr.ASR_POLICY; bump
asr.ASR_PROMPT_VERSION on any prompt text change. T3 must fold VERIFIER_POLICY
(both halves), not just VERIFIER_VERSION, into the render cache key.

Claimed scope: caught every labeled contiguous omission of 8 or more script
tokens in calibration; 6-7 tokens is untested and a real 6-token skip often
aligns to a net deficit of 5, so it may be missed (see VerifyThresholds for the
calibration claim and its limits). It does not
detect changed numbers, negations, repetitions or added speech. See the design
doc, "Verification".

Alignment: difflib matching blocks over normalized tokens. Blocks of at least
``anchor_min`` tokens are anchors; the script-side gaps between consecutive
anchors (and before the first / after the last) are candidate spans. A span is
flagged when it is long (>= min_span_words script tokens) and the transcript
side is much shorter (<= max_span_ratio of it), OR when its net deficit (script
tokens minus transcript tokens in the gap, ``net_missing``) reaches
``net_deficit_min`` (None turns that rule off). Recall
counts ALL matched script tokens, not only anchored ones. It is reported true
(matched / script tokens); the ``recall_floor`` is applied to padded recall
(unmatched tokens measured against at least ``recall_min_tokens``), so a chunk
shorter than that gets an absolute bound (15 unmatched tokens at the defaults)
instead of a proportion two misheard names can break. Coordinates are
indices into the normalized token lists, not characters or seconds.

``Span.heard`` and ``Verdict.transcript`` are diagnostics only: they record what
the ASR produced so a verdict can be explained afterwards, and nothing in the
alignment, flagging or recall reads them.
"""

from __future__ import annotations

import difflib
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from typing import Any, Literal

from pipeline.tts.asr import (
    ASR_MODEL,
    ASR_POLICY,
    ASR_PROMPT_VERSION,
    Transcription,
    TranscriptionUnavailable,
)
from pipeline.tts.normalize import normalize_tokens


VERIFIER_VERSION = "5"


def verifier_policy(asr_policy: str = ASR_POLICY) -> str:
    """Both halves of the policy for a given ASR policy string."""
    return f"verifier-v{VERIFIER_VERSION}|{asr_policy}"


VERIFIER_POLICY = verifier_policy()
_EXCERPT_TOKENS = 30


@dataclass(frozen=True)
class VerifyThresholds:
    """The T5-calibrated thresholds (verifier v2) plus the v3 ``recall_min_tokens``
    padding described below (``DEFAULT_THRESHOLDS``).

    Chosen on labeled audio-level evidence, not guessed; the evidence, its
    scope and its limits are in ``docs/plans/2026-09-30-gemini-tts-t5-evidence.md``.
    In short: on faithful dev renders (policy ``thinking-low``) no span had
    ``net_missing`` above 2 and recall was never below 0.973, while every
    labeled cut (8 to 80+ tokens, seven families) left its largest span with
    ``net_missing`` of at least 8 (single 8-token intervals of multi cuts
    aligned to 7). ``net_deficit_min=6`` sits between the two;
    ``recall_floor=0.95`` catches scattered losses that never form one span.
    The claim is "caught every labeled cut of these sizes and families", never
    "catches every omission of N tokens"; see the evidence doc for what the
    evidence does not cover.

    ``recall_min_tokens`` (v3): T5 validated the recall floor only on chunks of
    306+ tokens. Below 300 tokens the floor is an absolute bound of 15 unmatched
    tokens, not a proportion two misheard names can break; contiguous drops are
    still caught by the span rules. Evidence:
    ``docs/plans/2026-09-30-gemini-tts-t5-evidence.md``.
    """

    anchor_min: int = 3
    min_span_words: int = 12
    max_span_ratio: float = 0.5
    recall_floor: float = 0.95
    # Also flag a span whose net_missing (script tokens minus transcript tokens
    # in the gap) reaches this. None = off. It catches a cut merged with nearby
    # substitution noise, where the ratio test misses (the T2 blind spot).
    net_deficit_min: int | None = 6
    # v3: the recall floor measures unmatched tokens against at least this many
    # tokens ("padded recall"). 1 reproduces the v2 rule at every length.
    recall_min_tokens: int = 300

    def __post_init__(self) -> None:
        if self.anchor_min < 1:
            raise ValueError(f"anchor_min must be >= 1, got {self.anchor_min}")
        if self.min_span_words < 1:
            raise ValueError(f"min_span_words must be >= 1, got {self.min_span_words}")
        if not 0.0 <= self.max_span_ratio <= 1.0:
            raise ValueError(
                f"max_span_ratio must be in [0, 1], got {self.max_span_ratio}"
            )
        if not 0.0 <= self.recall_floor <= 1.0:
            raise ValueError(f"recall_floor must be in [0, 1], got {self.recall_floor}")
        if self.net_deficit_min is not None and self.net_deficit_min < 1:
            raise ValueError(
                f"net_deficit_min must be None or >= 1, got {self.net_deficit_min}"
            )
        if self.recall_min_tokens < 1:
            raise ValueError(
                f"recall_min_tokens must be >= 1, got {self.recall_min_tokens}"
            )


DEFAULT_THRESHOLDS = VerifyThresholds()


def _recall_fails(matched: int, total: int, th: VerifyThresholds) -> bool:
    """The recall-floor rule (v3): unmatched tokens measured against at least
    ``recall_min_tokens``. For ``total >= recall_min_tokens`` this is exactly
    ``matched / total < recall_floor`` (the v2 rule, same float expression),
    so long-chunk verdicts are unchanged; below it the floor is an absolute
    bound of ``(1 - recall_floor) * recall_min_tokens`` unmatched tokens.

    Documented limit: with the defaults this can never fire on a chunk of 15
    tokens or fewer (unmatched <= total <= 15). A wholly dropped chunk of 6-15
    tokens is still caught by the net-deficit span rule (net_missing >= 6), but
    a wholly dropped chunk of 5 or fewer tokens, which v2 flagged, now passes at
    chunk level. That needs a tiny ``chunk_text`` tail, and 5 tokens is below
    the span rule's own floor anyway."""
    if total <= 0:
        return False
    padded = max(total, th.recall_min_tokens)
    return (padded - (total - matched)) / padded < th.recall_floor


Status = Literal["pass", "omission"]


def _jsonable(value: Any) -> Any:
    """``asdict`` keeps tuples as tuples; reports want plain JSON lists."""
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


@dataclass(frozen=True)
class Span:
    """A script-side gap between anchors. ``flagged`` marks a suspected omission."""

    script_start: int
    script_end: int
    transcript_start: int
    transcript_end: int
    script_words: int
    transcript_words: int
    net_missing: int
    flagged: bool
    excerpt: str  # the first <=30 normalized script tokens of the span
    # Diagnostic only: the first <=30 normalized transcript tokens of the gap
    # (what the ASR said where the script has ``excerpt``); "" if it said nothing.
    heard: str = ""


@dataclass(frozen=True)
class Analysis:
    status: Status
    # "ok" | "empty_script" | "long_unmatched_span" | "recall_below_floor", and,
    # from project_chunks only when the whole episode passed but a chunk failed
    # the recall floor: "chunk_recall_below_floor". ``recall`` below is always
    # the TRUE matched/total; the floor is applied to padded recall (_recall_fails).
    reasons: tuple[str, ...]
    recall: float | None  # None only when the script has no tokens
    script_tokens: int
    transcript_tokens: int
    matched_tokens: int
    longest_span_words: int  # max script_words over all candidate spans; 0 if none
    spans: tuple[Span, ...]  # every candidate gap with >= 1 script token, in order
    thresholds: VerifyThresholds

    def to_dict(self) -> dict:
        return _jsonable(asdict(self))


@dataclass(frozen=True)
class ChunkProjection:
    """Per-chunk view of a whole-episode alignment. Diagnostic: T3 aligns each
    chunk in isolation against its own ASR, which can differ."""

    index: int
    chars: int
    script_tokens: int
    matched_tokens: int
    recall: float | None
    flagged_spans: int
    status: Status


# v5 (my-podcasts-9p3.19): the comparison view. Our own quote and footnote
# scaffolding is not speech anyone needs to hear twice: Gemini TTS skips some of
# these markers in runs of dialogue quotes, and Gemini ASR leaves out some it did
# hear, so they turned faithful Levine chunks into recall-floor omissions.
_SCAFFOLDING: tuple[tuple[str, ...], ...] = tuple(
    (*head, edge)
    for head in (("block", "quote"), ("blockquote",), ("footnote",))
    for edge in ("begins", "ends")
)


@dataclass(frozen=True)
class _View:
    """Tokens as compared, each with its ``[start, end)`` in the normalized list."""

    tokens: list[str]
    origin: list[tuple[int, int]]


def _strip_scaffolding(tokens: list[str], offset: int = 0) -> _View:
    out: list[str] = []
    origin: list[tuple[int, int]] = []
    i = 0
    while i < len(tokens):
        for marker in _SCAFFOLDING:
            if tuple(tokens[i : i + len(marker)]) == marker:
                i += len(marker)
                break
        else:
            out.append(tokens[i])
            origin.append((offset + i, offset + i + 1))
            i += 1
    return _View(out, origin)


def _join_compounds(view: _View, vocab: set[str]) -> _View:
    """Join an adjacent pair when the joined word is in ``vocab`` (left to right)."""
    out: list[str] = []
    origin: list[tuple[int, int]] = []
    t, o = view.tokens, view.origin
    i = 0
    while i < len(t):
        if i + 1 < len(t) and t[i] + t[i + 1] in vocab:
            out.append(t[i] + t[i + 1])
            origin.append((o[i][0], o[i + 1][1]))
            i += 2
        else:
            out.append(t[i])
            origin.append(o[i])
            i += 1
    return _View(out, origin)


def _comparison_views(
    script_parts: list[list[str]], transcript: list[str]
) -> tuple[list[_View], _View]:
    """What the aligner compares (v5): scaffolding dropped on both sides, and a
    compound written one way on one side and another way on the other
    ("co-worker"/"coworker", "chat bot"/"chatbot") joined on both sides. The
    vocabulary is the union of both sides, so the same pair is joined
    everywhere it occurs. Script parts are chunks (one for ``analyze``); a
    pair is never joined across a chunk boundary. Origins index the
    concatenated normalized script, so spans can be reported in the
    coordinates calibration labels use."""
    stripped: list[_View] = []
    offset = 0
    for part in script_parts:
        stripped.append(_strip_scaffolding(part, offset))
        offset += len(part)
    heard = _strip_scaffolding(transcript)
    vocab = {w for v in stripped for w in v.tokens} | set(heard.tokens)
    return [_join_compounds(v, vocab) for v in stripped], _join_compounds(heard, vocab)


def _to_normalized(
    spans: list[Span], script: _View, n_script: int, heard: _View, n_heard: int
) -> list[Span]:
    """Report span coordinates as indices into the normalized token lists."""

    def bounds(view: _View, start: int, end: int, n: int) -> tuple[int, int]:
        if end > start:
            return view.origin[start][0], view.origin[end - 1][1]
        at = view.origin[start][0] if start < len(view.origin) else n
        return at, at

    out = []
    for s in spans:
        a0, a1 = bounds(script, s.script_start, s.script_end, n_script)
        b0, b1 = bounds(heard, s.transcript_start, s.transcript_end, n_heard)
        out.append(
            replace(
                s,
                script_start=a0,
                script_end=a1,
                transcript_start=b0,
                transcript_end=b1,
            )
        )
    return out


def _align(
    script: list[str], transcript: list[str], th: VerifyThresholds
) -> tuple[list[bool], list[Span]]:
    sm = difflib.SequenceMatcher(a=script, b=transcript, autojunk=False)
    blocks = [b for b in sm.get_matching_blocks() if b.size > 0]
    matched = [False] * len(script)
    for b in blocks:
        for i in range(b.a, b.a + b.size):
            matched[i] = True
    anchors = [(b.a, b.b, b.size) for b in blocks if b.size >= th.anchor_min]
    anchors.append((len(script), len(transcript), 0))  # sentinel: closes the tail gap
    spans: list[Span] = []
    prev_a = prev_b = 0
    for a, b, size in anchors:
        if a > prev_a:
            s_words, t_words = a - prev_a, max(0, b - prev_b)
            spans.append(
                Span(
                    script_start=prev_a,
                    script_end=a,
                    transcript_start=prev_b,
                    transcript_end=prev_b + t_words,
                    script_words=s_words,
                    transcript_words=t_words,
                    net_missing=s_words - t_words,
                    flagged=(
                        s_words >= th.min_span_words
                        and t_words <= th.max_span_ratio * s_words
                    )
                    or (
                        th.net_deficit_min is not None
                        and s_words - t_words >= th.net_deficit_min
                    ),
                    excerpt=" ".join(script[prev_a : min(a, prev_a + _EXCERPT_TOKENS)]),
                    heard=" ".join(
                        transcript[
                            prev_b : min(prev_b + t_words, prev_b + _EXCERPT_TOKENS)
                        ]
                    ),
                )
            )
        prev_a, prev_b = a + size, b + size
    return matched, spans


def _analysis(
    script: list[str],
    transcript: list[str],
    matched: list[bool],
    spans: list[Span],
    th: VerifyThresholds,
) -> Analysis:
    if not script:
        return Analysis(
            "pass", ("empty_script",), None, 0, len(transcript), 0, 0, (), th
        )
    n_matched = sum(matched)
    recall = n_matched / len(script)
    reasons = []
    if any(s.flagged for s in spans):
        reasons.append("long_unmatched_span")
    if _recall_fails(n_matched, len(script), th):
        reasons.append("recall_below_floor")
    return Analysis(
        status="omission" if reasons else "pass",
        reasons=tuple(reasons) or ("ok",),
        recall=recall,
        script_tokens=len(script),
        transcript_tokens=len(transcript),
        matched_tokens=n_matched,
        longest_span_words=max((s.script_words for s in spans), default=0),
        spans=tuple(spans),
        thresholds=th,
    )


def analyze(
    script_text: str,
    transcript_text: str,
    thresholds: VerifyThresholds = DEFAULT_THRESHOLDS,
) -> Analysis:
    script = normalize_tokens(script_text)
    transcript = normalize_tokens(transcript_text)
    (s_view,), t_view = _comparison_views([script], transcript)
    matched, spans = _align(s_view.tokens, t_view.tokens, thresholds)
    a = _analysis(s_view.tokens, t_view.tokens, matched, spans, thresholds)
    return replace(
        a,
        spans=tuple(
            _to_normalized(spans, s_view, len(script), t_view, len(transcript))
        ),
    )


def project_chunks(
    chunks: list[str],
    transcript_text: str,
    thresholds: VerifyThresholds = DEFAULT_THRESHOLDS,
) -> tuple[Analysis, list[ChunkProjection]]:
    """Align a whole episode once; report it whole and projected per chunk.

    Token ranges come from normalizing each chunk separately and concatenating,
    so chunk boundaries are exact in token space. The whole-episode status is
    an omission if the whole analysis is one OR any chunk's projection is (then
    with reason ``chunk_recall_below_floor``). A flagged span is
    attributed to a chunk only if the chunk holds a substantial share of the
    span's unmatched tokens; see ``_span_belongs_to_chunk``.
    """
    normalized = [normalize_tokens(c) for c in chunks]
    transcript_n = normalize_tokens(transcript_text)
    views, t_view = _comparison_views(normalized, transcript_n)
    per_chunk = [v.tokens for v in views]
    script = [t for toks in per_chunk for t in toks]
    transcript = t_view.tokens
    matched, spans = _align(script, transcript, thresholds)
    whole = _analysis(script, transcript, matched, spans, thresholds)
    s_view = _View(script, [o for v in views for o in v.origin])
    whole = replace(
        whole,
        spans=tuple(
            _to_normalized(
                spans,
                s_view,
                sum(len(n) for n in normalized),
                t_view,
                len(transcript_n),
            )
        ),
    )

    projections: list[ChunkProjection] = []
    start = 0
    for i, (chunk, toks) in enumerate(zip(chunks, per_chunk, strict=True)):
        end = start + len(toks)
        n = sum(matched[start:end])
        flagged = sum(
            1
            for s in spans
            if s.flagged and _span_belongs_to_chunk(s, matched, start, end, thresholds)
        )
        recall = n / len(toks) if toks else None
        bad = flagged > 0 or (bool(toks) and _recall_fails(n, len(toks), thresholds))
        projections.append(
            ChunkProjection(
                index=i,
                chars=len(chunk),
                script_tokens=len(toks),
                matched_tokens=n,
                recall=recall,
                flagged_spans=flagged,
                status="omission" if bad else "pass",
            )
        )
        start = end
    # A passing whole has no flagged span, so a failing chunk can only have
    # failed on its own recall (flagged_spans is 0 for every chunk here).
    if whole.status == "pass" and any(p.status == "omission" for p in projections):
        whole = replace(whole, status="omission", reasons=("chunk_recall_below_floor",))
    return whole, projections


def _span_belongs_to_chunk(
    span: Span, matched: list[bool], start: int, end: int, th: VerifyThresholds
) -> bool:
    """Is a flagged span substantially *this chunk's* omission?

    A span merely touching a chunk (one substituted word at its edge, next to a
    wholly dropped neighbour) must not flag it. Attribute the span only when the
    span's UNMATCHED script tokens inside the chunk reach
    ``max(anchor_min, 0.25 * min(chunk_tokens, span_unmatched_total))``.
    """
    lo, hi = max(span.script_start, start), min(span.script_end, end)
    if lo >= hi:
        return False
    inside = sum(1 for i in range(lo, hi) if not matched[i])
    total = sum(1 for i in range(span.script_start, span.script_end) if not matched[i])
    return inside >= max(th.anchor_min, 0.25 * min(end - start, total))


Transcriber = Callable[[bytes, str], Transcription]


@dataclass(frozen=True)
class AsrInfo:
    model: str
    prompt_version: str
    finish_reason: str
    elapsed_s: float
    input_tokens: int | None
    output_tokens: int | None
    thinking_tokens: int | None
    transcript_chars: int
    policy: str | None = None  # the transcriber's ASR policy; None = unknown


@dataclass(frozen=True)
class Verdict:
    status: Literal["pass", "omission", "unavailable"]
    reasons: tuple[str, ...]
    detail: str  # human-readable; "" when nothing to add
    analysis: Analysis | None
    asr: AsrInfo | None
    thresholds: VerifyThresholds
    verifier_version: str
    verifier_policy: str  # VERIFIER_POLICY: what T3's cache key must include
    mode: Literal["chunk"]
    # Diagnostic only: the raw ASR text whenever a transcription came back
    # (including ``asr_empty``); None when the transcriber raised.
    transcript: str | None = None

    @property
    def recall(self) -> float | None:
        return self.analysis.recall if self.analysis else None

    def to_dict(self) -> dict:
        return _jsonable(asdict(self))


def _unavailable(
    reason: str,
    detail: str,
    th: VerifyThresholds,
    asr: AsrInfo | None,
    policy: str = VERIFIER_POLICY,
    transcript: str | None = None,
) -> Verdict:
    return Verdict(
        "unavailable",
        (reason,),
        detail,
        None,
        asr,
        th,
        VERIFIER_VERSION,
        policy,
        "chunk",
        transcript,
    )


def verify_audio(
    audio: bytes,
    mime_type: str,
    script_text: str,
    *,
    transcriber: Transcriber,
    thresholds: VerifyThresholds = DEFAULT_THRESHOLDS,
) -> Verdict:
    """Verify one rendered chunk. The transcriber never sees ``script_text``.

    Only ``TranscriptionUnavailable`` becomes "unavailable"; any other
    exception from the transcriber is a bug and propagates.

    The verdict's ``verifier_policy`` names the ASR policy actually used: the
    transcription's own, else the transcriber's ``policy`` attribute, else the
    production default ``ASR_POLICY``.
    """
    declared = getattr(transcriber, "policy", None)
    fallback_policy = declared if isinstance(declared, str) and declared else ASR_POLICY
    try:
        tr = transcriber(audio, mime_type)
    except TranscriptionUnavailable as exc:
        usage = exc.usage
        info = None
        if usage is not None:
            # The call answered (blocked, empty, incomplete): keep what it used so
            # callers' token totals stay known. finish_reason / transcript_chars
            # are the response's own (no candidates: "NONE" and 0).
            model = getattr(transcriber, "model", None)
            version = getattr(transcriber, "prompt_version", None)
            info = AsrInfo(
                model=model if isinstance(model, str) and model else ASR_MODEL,
                prompt_version=(
                    version
                    if isinstance(version, str) and version
                    else ASR_PROMPT_VERSION
                ),
                finish_reason=usage.finish_reason,
                elapsed_s=usage.elapsed_s,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                thinking_tokens=usage.thinking_tokens,
                transcript_chars=usage.transcript_chars,
                policy=fallback_policy,
            )
        return _unavailable(
            exc.reason, str(exc), thresholds, info, verifier_policy(fallback_policy)
        )
    policy = verifier_policy(tr.policy or fallback_policy)
    info = AsrInfo(
        model=tr.model,
        prompt_version=tr.prompt_version,
        finish_reason=tr.finish_reason,
        elapsed_s=tr.elapsed_s,
        input_tokens=tr.input_tokens,
        output_tokens=tr.output_tokens,
        thinking_tokens=tr.thinking_tokens,
        transcript_chars=len(tr.text),
        policy=tr.policy,
    )
    if not normalize_tokens(tr.text):
        return _unavailable(
            "asr_empty",
            "transcript has no word tokens",
            thresholds,
            info,
            policy,
            tr.text,
        )
    a = analyze(script_text, tr.text, thresholds)
    return Verdict(
        a.status,
        a.reasons,
        "",
        a,
        info,
        thresholds,
        VERIFIER_VERSION,
        policy,
        "chunk",
        tr.text,
    )
