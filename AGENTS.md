# My Podcasts Agent Guide

Quick start and navigation for humans and coding agents.

## Quick Start

1. Sync dependencies:
   - `uv sync`
2. Run tests:
   - `uv run pytest`
3. Check consumer service:
   - `sudo systemctl status my-podcasts-consumer --no-pager`
4. Restart consumer (after code changes):
   - `sudo systemctl restart my-podcasts-consumer`
5. Sync source caches:
   - `uv run python -m pipeline sync-sources`
6. Subscription URLs:
   - Main: `https://podcast.mohrbacher.dev/feed.xml`
   - Levine: `https://podcast.mohrbacher.dev/feeds/levine.xml`
   - Yglesias: `https://podcast.mohrbacher.dev/feeds/yglesias.xml` (email posts; also the audio-derived "Report:" episodes of The Argument)
   - Silver Bulletin: `https://podcast.mohrbacher.dev/feeds/silver.xml`
   - The Rundown: `https://podcast.mohrbacher.dev/feeds/the-rundown.xml` (created on first episode)
   - FP Digest: `https://podcast.mohrbacher.dev/feeds/fp-digest.xml`
   - Aaronson: `https://podcast.mohrbacher.dev/feeds/aaronson.xml`
   - ChinaTalk: `https://podcast.mohrbacher.dev/feeds/chinatalk.xml`
   - Astral Codex Ten (paid posts only): `https://podcast.mohrbacher.dev/feeds/acx.xml` (created on first episode)
   - Papers (one-off arXiv reports): `https://podcast.mohrbacher.dev/feeds/papers.xml`

## Docs TOC

- **Roadmap (start here for "what's next"): `docs/ROADMAP.md`** — ordered work
  spine, the per-piece execution discipline, and the facts that must survive a
  context compaction. Beads hold issue detail; the roadmap holds order and
  rationale.
- Domain guides:
  - `pipeline/AGENTS.md`
- Agent skills:
  - `.agents/skills/monitoring-my-podcasts-pipeline/SKILL.md`
  - `.agents/skills/monitoring-my-podcasts-pipeline/REFERENCE.md`
  - `.agents/skills/operating-daily-podcast-jobs/SKILL.md`
  - `.agents/skills/resetting-errored-daily-jobs/SKILL.md`
  - `.agents/skills/shipping-my-podcasts-workers/SKILL.md`
  - `.agents/skills/shipping-my-podcasts-workers/REFERENCE.md`
  - `.agents/skills/operating-things-happen-digest/SKILL.md`
  - `.agents/skills/operating-things-happen-digest/REFERENCE.md`

## Asset Locations

- Podcast artwork source files:
  - `assets/podcast/cover-general.jpg`
  - `assets/podcast/cover-levine.jpg`
  - `assets/podcast/cover-yglesias.jpg`
  - `assets/podcast/cover-silver.jpg`
  - `assets/podcast/cover-things-happen.jpg`
  - `assets/podcast/cover-dwarkesh.jpg`
  - `assets/podcast/cover-acx.jpg` (ACX's Substack logo, upscaled to 1400x1400)
- Artwork served via worker URLs:
  - `https://podcast.mohrbacher.dev/cover-general.jpg`
  - `https://podcast.mohrbacher.dev/cover-levine.jpg`
  - `https://podcast.mohrbacher.dev/cover-yglesias.jpg`
  - `https://podcast.mohrbacher.dev/cover-silver.jpg`
  - `https://podcast.mohrbacher.dev/cover-things-happen.jpg`
  - `https://podcast.mohrbacher.dev/cover-dwarkesh.jpg`
  - `https://podcast.mohrbacher.dev/cover-acx.jpg`

## Downstream Reader: reading-archive

`~/projects/reading-archive` (searchable archive of Zvi, ACX, Levine, Slow Boring) **reads**
R2 `inbox/raw/*.eml` and each object's `route_tag` custom metadata (read-only token), and keys
archive sources off the tags `levine`, `yglesias` and `acx`. Expiring or moving `inbox/raw`,
renaming those tags, or dropping the `route_tag` metadata silently breaks it. It never writes
here.

## Core Paths

- Email parser: `email_processor/`
- Pipeline + feed generation: `pipeline/`
- Email ingest worker: `workers/email-ingest/`
- Podcast serving worker: `workers/podcast-serve/`
- The Rundown pipeline: `pipeline/rundown_writer.py` (script generator), `pipeline/exa_client.py` (Exa wrapper)
- Directive→article matching (Rundown): `pipeline/article_resolver.py` (shared cascade + slugify), used by `pipeline/__main__.py:find_rundown_article_source`, `pipeline/things_happen_collector.py` (Exa trigger), and `pipeline/show_notes.py`
- Transcript report path (chinatalk, yglesias, silver): `pipeline/transcript_detect.py` (shared detector), `pipeline/transcript_report.py` (prompt registry + gate, called from `pipeline/processor.py`)
- Shared model-call report mechanics: `pipeline/report_engine.py` (the model call via `pipeline/llm_client.py`, `<script>`/`<summary>` extraction, publish-boundary refusals) — the **only** implementation, used by `transcript_report.py`, `report_writer.py`, `rundown_writer.py`, and `fp_writer.py`. Split into `fetch_report_text` (session lifecycle) and `parse_report` (extraction + every refusal), with `run_report_prompt` as their composition; the daily writers compose the halves themselves so they can persist raw model output between the two
- TTS renderer: `pipeline/tts/` (`render_episode`: chunk → OpenAI PCM → one mp3 encode; per-feed voice lives only in `FEED_VOICES` in `pipeline/tts/config.py`; `render_episode` renders a Gemini primary through `pipeline/tts/gemini_phase.py` (a killable child process: synth + per-chunk ASR verification, falling back to whole-episode OpenAI on any problem); **every active feed renders Gemini `gemini-3.8-flash-lite-tts`** with its own voice (the-rundown Kore, fp-digest Alnilam, levine Enceladus, yglesias Sulafat, silver Charon, chinatalk Erinome, aaronson Sadaltager, acx Iapetus; each falls back to its old OpenAI voice: nova, onyx, ash, shimmer, echo, alloy, fable (acx, new on 2026-12-01: sage); T6 `my-podcasts-9p3.7`, T7 `9p3.8`, the other four 2026-11-20), only `general` and slugs not in `FEED_VOICES` (one-off `papers`, `dwarkesh`; `nova`) are still OpenAI; completed-render cache `/persist/my-podcasts/tts-cache/`, per-attempt manifests `/persist/my-podcasts/tts-renders/<feed>/`). Design: `docs/plans/2026-09-30-gemini-tts-design.md`. Operator notes: `pipeline/AGENTS.md` ("TTS renderer"); verifier: `pipeline/tts/verify.py` (+ `normalize.py`, `asr.py`, `segment.py`; CLI `tts-verify`); local voice audition: `pipeline/tts/audition.py` (CLI `tts-audition`, never publishes)
- Podcast audio reports (The Argument, from the public audio): `pipeline/podcast_sources.py` (source registry), `podcast_feed.py` (RSS parse), `podcast_download.py`, `podcast_transcribe.py` (Gemini ASR in ~10-min pieces), `podcast_writer.py`, `podcast_report.py` (`run_episode_to_script`), `podcast_child.py` (killable child), `podcast_jobs.py` (identity + admission), `podcast_publish.py`, `podcast_poller.py` (discovery), `podcast_executor.py`; queue state in `pipeline/db.py` (`podcast_episodes`); CLI `podcast-report`. See "Podcast Audio Reports (The Argument)"
- One-off episodes (source adapters): `pipeline/sources.py` (adapter registry + dispatch), `pipeline/document.py` (`Document` model), `pipeline/substack.py` (Substack API ingest + HTML normalization), `pipeline/arxiv.py` (arXiv paper adapter), `pipeline/report_writer.py` (style-keyed report writer)

## Where To Start

- Daily podcast operations and incident response: `pipeline/AGENTS.md`
- Whole-system health checks: `.agents/skills/monitoring-my-podcasts-pipeline/SKILL.md`
- Stuck or errored Rundown / FP Digest jobs: `.agents/skills/operating-daily-podcast-jobs/SKILL.md`
- Resetting errored jobs via CLI: `.agents/skills/resetting-errored-daily-jobs/SKILL.md`
- Rundown-specific writer / collection behavior: `.agents/skills/operating-things-happen-digest/SKILL.md`

## The Rundown Pipeline

Daily current-affairs digest covering business, technology, AI, law, media, science, and culture (excluding foreign policy). Fully automated, no human-in-the-loop. Triggered by systemd timer Mon-Fri at 4:30 AM ET.

**Sources (all co-equal, read from persistent caches with adaptive lookback):**
- Matt Levine's "Things Happen" links (extracted from email, cached to `/persist/my-podcasts/levine-cache/`)
- Semafor RSS (`semafor.com/rss.xml`) — articles classified by Gemini Flash-Lite at cache sync time into `fp`, `th`, `both`, or `skip` via `Routing:` header
- Zvi Mowshowitz / "Don't Worry About the Vase" (`thezvi.substack.com/feed`) — AI roundup sections split by topic, essays kept whole. Persistent cache at `/persist/my-podcasts/zvi-cache/` (180-day retention).

**Subscription:** `https://podcast.mohrbacher.dev/feeds/the-rundown.xml`

**Category:** News

**Flow:**
1. Systemd timer triggers, or CLI: `uv run python -m pipeline the-rundown [--date YYYY-MM-DD] [--dry-run [--lookback N]]`. **The CLI only enqueues a job row; the consumer executes it.** See "Daily Job Execution Model" below.
2. `things_happen_collector.py` reads Levine links from cache, Semafor from cache, syncs Zvi cache — all within adaptive lookback window. Routes FP-flagged links to `/persist/my-podcasts/fp-routed-links/` for FP Digest.
3. `things_happen_editor.py` (Gemini Flash-Lite) triages into 3-5 themes, selects 8-12 stories, writes `plan.json`
4. Exa enrichment for selected stories whose Levine article measured a non-`live` `source_tier` (`paywalled`/`http_error`/`fetch_error`), unioned with any directive the editor separately flagged `needs_exa` — the measured fetch tier drives this, not the editor's headline-only guess. Semafor/Zvi stories have no Levine article to match, so the tier half cannot fire for them — they come from cache with real body text already — but they still fire when the editor flags `needs_exa`, which is the union preserving today's behavior. Matching a directive to its Levine article is by slug, not raw headline equality. The search excludes the article's own origin domain plus a fixed deny-list of paywall-circumvention mirrors (`archive.ph` and friends) so retrieved text never launders a paywalled read through a bypass site.
5. Open-access text found this way is **appended** to the stub, never used to replace it — the stub's true headline still anchors the section, so a wrong-story search result degrades the section rather than fabricating a confident narration under the wrong headline
6. `rundown_writer.py` generates script with one model call (`report_engine` → `llm_client`, synchronous, no agent); the writer prompt is told to name the outlet when it draws facts from that appended coverage
7. `things_happen_processor.py` runs TTS (`pipeline/tts`) + publishes to R2 + updates feed

**Writer prompt assembly (structural, not just descriptive):** `_assemble_writer_inputs`
builds one ordered `list[tuple[theme, article_texts]]` — "sections" — and
`build_rundown_prompt` renders that list verbatim. Nothing downstream re-derives or
filters the theme set. Ordering: plan themes keep `plan.themes` order; a theme with zero
resolved articles is omitted entirely (no bare `## Theme` header can reach the model); a
directive whose `theme` is absent from `plan.themes` (an "orphan" — the editor invented a
near-miss name instead of using a listed one) is appended as its own trailing section,
under its own name, in first-seen order — **never** fuzzy-matched onto a similar plan
theme, because that would trade a visible drop for an invisible miscategorization.
`build_rundown_prompt` derives `TODAY'S THEMES` from the section names it is given, so the
announced theme list and the rendered `STORIES BY THEME` block are the same set by
construction; it also independently skips any section with no articles as a second guard.
Both `--dry-run` and the consumer call the same `_assemble_writer_inputs`, so a
`--dry-run` + `publish-script` episode matches what the consumer would have produced (this
was not always true — the dry-run path used to hand-roll its own assembly loop with no Exa
append, the same "second drifted implementation" shape as `my-podcasts-78b`).

This mattered in practice, not just in theory: replaying 8 historical work dirs through
the new assembler (pre/post diff) recovered a genuine Semafor story — "White House's AI
framework close-hold fuels industry concerns," and a sibling piece the next day — that had
been silently dropped under the invented theme `'AI Safety & Regulation'` in two separate
episodes. 3 of the 8 plans rendered byte-identical; the other 5 differed only by a removed
empty header and, in two of them, that recovered story.

**Key modules:**
- `pipeline/llm_client.py` — the one model call every writer makes: a streamed Anthropic Messages API request through the local TeamClaude proxy (`http://127.0.0.1:3457`, the one goose-serve uses; no key held here), model `claude-opus-5-5`, adaptive thinking at effort `medium` (what OpenCode's build agent used). 900 s wall-clock deadline; transient failures before any text are retried 3 times; a reply that did not end with `end_turn` is refused. Overrides: `MY_PODCASTS_LLM_URL`, `MY_PODCASTS_LLM_MODEL`, `MY_PODCASTS_LLM_EFFORT`. Replaced `opencode_client.py` when OpenCode serve was retired on devbox (workstation#1119, bead `my-podcasts-5fv`)
- `pipeline/rundown_writer.py` — synchronous script generator (one model call); `build_rundown_prompt(sections, date_str, context_scripts)` renders the ordered sections built by `_assemble_writer_inputs`
- `pipeline/things_happen_collector.py` — article collection, Semafor integration, Zvi integration, FP routing
- `pipeline/things_happen_editor.py` — Gemini AI for themed research plan (story selection, priority, FP flagging)
- `pipeline/zvi_cache.py` — Zvi RSS fetch, roundup splitting, persistent cache
- `pipeline/exa_client.py` — Exa search API wrapper (bounded with a 30s timeout, `exclude_domains` support), plus `exa_file_path`/`exa_text_if_hit` (the `Result: hit` gate) and `exa_result_sections` (header-stripped view fed to the writer)
- `pipeline/consumer.py` — `_assemble_writer_inputs` resolves each selected directive to article text via `__main__.find_rundown_article_source`, appends open-access coverage to stubs, and builds the ordered `sections` list described above; also used by the `--dry-run` path
- `pipeline/rss_sources.py` — RSS source definitions, `SEMAFOR`, `categorize_semafor_article()` (legacy fallback)
- `pipeline/source_cache.py` — Persistent cache sync for Semafor (with LLM routing), Antiwar RSS, and Antiwar homepage
- `pipeline/run_stats.py` — content-acquisition funnel: `collect_run_stats`, `render_report`, `append_jsonl`
- `pipeline/alerts.py` — `send_alert`, posts plain text to the Telegram General topic via pigeon
- `pipeline/gemini_quota.py` — leaf: `account_quota_code(exc)` (finds a 402/429 `google.genai` `APIError` through `__cause__`/`__context__`) and `alert_account_quota(exc, where)` (one bounded alert per 6 h); the consumer's Rundown/FP failure handlers call it
- `pipeline/pigeon.py` — pigeon daemon URL + auth headers, used by `alerts`

**Content-acquisition funnel:** every Rundown script stage emits a funnel report
to the Telegram General topic and appends a line to
`/persist/my-podcasts/run-stats.jsonl`. It answers "how much real article text
actually reached the writer" — the question that went unanswered for months while
93% of Levine articles arrived as bare headlines.

Render the funnel for any existing work dir:

```bash
uv run python -m pipeline run-stats --work-dir /tmp/the-rundown-<job_id> [--send]
```

Reading the report: `IN` is candidates found per source, `DEDUP` how many were
already covered, `FETCH` the per-tier outcome of fetching Levine links
(`live` means real body text; `paywalled`/`http_error`/`fetch_error` all mean the
writer got a headline), `EXA` the enrichment hit rate, `WRITE` what reached the
writer, `OUT` the resulting script. The `paywalled:` domain histogram names the
publishers worth routing around.

A `WRITE` bucket suffixed `+exa` (e.g. `paywalled+exa`) means that stub got
open-access coverage appended before reaching the writer; the plain bucket
(bare `paywalled`) means it did not. When any appending happened, the `WRITE`
line also grows a trailing `, N +open-access` count — its absence means zero
appends that run, not that the field doesn't exist. **Scale expectations:**
measured across 8 real runs, only ~1.2 of ~4.75 selected stories per episode
are Levine stubs (`[0, 1, 0, 3, 1, 2, 1, 2]` stubs/run) — `EXA 2 flagged` is a
healthy day, and `EXA 0 flagged` is legitimate on a light one. A single run's
report cannot confirm or refute whether this feature is working; only a
week of `run-stats.jsonl` history can.

Each `writer_inputs.json` entry also carries `reached_prompt` (bool) and
`miss_reason` (`no_index` / `index_unreadable` / `index_no_match` / `slug_ambiguous`,
or `None` on a hit — see `find_rundown_article_source`'s docstring for why a miss has
exactly one reason, not one per lookup stage it cascades through). `reached_prompt` is derived
from whether the directive's theme survived into the section list that
`_assemble_writer_inputs` built — deliberately not from `bool(text)`, which would be
tautological against `chars` and could never catch section assembly dropping a story.
Note the one hop it does *not* cover: it trusts that `build_rundown_prompt` renders
every non-empty section verbatim (true today, and pinned by the legacy-equivalence
test), so a future filter added inside the renderer would not show up here. If `WRITE`
shows a trailing `, N DROPPED-AFTER-RESOLVE(!)`, that is `dropped_before_prompt`:
entries with real resolved text (`chars > 0`) whose theme did not make it into any
assembled section. **This should always be 0.** Non-zero means section assembly lost
a story that had text — a bug to investigate, not a statistic to shrug at. A
bracketed `[misses: reason N, ...]` on the same line is the `miss_reason` histogram,
shown only when non-empty. Both fields are backward-compatible: historical
`writer_inputs.json` files predate them, and a missing key is treated as "unknown,"
never as `False` — so old work dirs never false-alarm on the new canary.

**Trending misses across the rename:** `run-stats.jsonl` lines written before
2026-08-17 carry the retired reason `index_no_overlap`; later lines carry
`index_no_match`. Union them when trending, or a chart will show one reason
vanishing and another appearing on the same day for no real reason.

## Directive→article matching

One resolver decides which article file a directive from the editor's `plan.json`
refers to: `pipeline/article_resolver.py`. It is a **leaf module** (imports nothing
from `pipeline`), so the collector, the consumer, `__main__`, and show notes can all
share it without an import cycle. Its cascade is **exact headline match, then
*unique* slug match** — and nothing else.

**There is deliberately no fuzzy tier, and restoring one would be a regression.**
A word-overlap fallback used to sit at the end of the cascade, scoring each indexed
file by how many of the headline's >3-char words appeared *anywhere in its body* and
accepting any score above zero. Measured across 54 real directives: a **wrong**
article scored at least one query word in **50 of 54** cases, reached half the query
words in 12, and in one case **tied the correct article at a perfect 4/4**, where the
winner was decided by dict iteration order. No threshold can separate those
distributions. Meanwhile exact+slug covered **54/54**.

Its worst property was structural: the tier only ran when exact *and* slug both
missed, and a common cause of that is *the correct article not being in the index at
all* (FP-routed, deduped, file gone). In that regime `best_score > 0` **guarantees** a
wrong match. Replaying real work dirs found exactly this — four directives resolving
to grotesquely unrelated articles, including 17.6 KB of a Mets ETF story under the
headline "Trade tensions mount ahead of Trump-Xi summit". All four were
`include_in_episode=False`, so none reached the writer, but the mechanism was live.

Two rules follow, and both are enforced in code:

- **Ambiguity is a miss, not a coin flip.** If two indexed headlines share a
  directive's slug (they can: slugs truncate at 50 chars), the resolver returns
  `slug_ambiguous` and the cascade **stops** — it does not fall through to the
  filesystem tiers, which would happily return `sorted()[0]` and undo the refusal.
- **Filesystem globs are anchored or unique.** Flat Levine articles match
  `\d+-{slug}\.md` exactly, because the old `*{slug}.md` was a *suffix* match (slug
  `ai` matched `00-openai.md`). Both halves matter: narrowing the glob to `*-{slug}.md`
  still matches `00-open-ai.md`, and only the fullmatch rejects it. The Zvi tier must
  substring-match by nature, so it returns a file only when exactly one matches. An
  empty slug (punctuation-only headline) skips the filesystem tiers entirely, since it
  would otherwise turn every glob into a wildcard.

  These rules hold in **both** `find_rundown_article_source` and
  `show_notes._find_article_file`. They were fixed in delivery first and the same
  defect was left standing in show notes until review caught it — if you change one,
  change both.

**The shadow candidate.** On a miss, `shadow_candidate` records what a
*headline-vs-headline* Jaccard matcher would have chosen — never bodies, never used
for resolution — into `writer_inputs.json` and the funnel's
`(N w/ shadow)` count. It exists because the corpus (10 work dirs) proved exact+slug
*sufficient over 10 days* but cannot bound how often the editor reformulates a
headline by **word substitution**.

**Word substitution is confirmed to happen — do not repeat the claim that it doesn't.**
Within hours of shipping the resolver, an FP Digest dry run produced a directive
reading `Nearly 4 million Afghan children...` against an article titled
`Nearly Four Million Afghan Children...`. Slugs `nearly-4-million-...` vs
`nearly-four-million-...` do not match, so the story resolved to nothing even though
its file was sitting on disk. Numerals versus spelled-out numbers is a *systematic*
reformulation, not a fluke, and slug matching cannot absorb it.

That instance was **pre-existing and unrelated to the resolver change** — verified by
running the identical work dir against the pre-change commit, which missed it too
(FP has no `headline_index.json`, so no index tier ran in either version). It is
recorded here as the first concrete evidence for the escalation question, not as a
regression.

**Read the shadow log carefully — a non-zero score is NOT evidence to restore fuzzy
matching.** The dominant miss cause is the correct article being absent from the
index entirely, and in that regime the shadow will by construction score some
plausible but *wrong* headline. Escalating requires checking candidates against
ground truth and separating a reformulation-shaped miss from an absent-article miss.
Read naively, the log would recreate the original bug with logged ammunition.

**Two slugify families, deliberately not unified.** The article family
(`article_resolver.slugify`, re-exported as `_slugify` by `things_happen_collector`,
`fp_collector`, `show_notes`, `zvi_cache`, `source_cache`) keeps non-ASCII
alphanumerics, because `str.isalnum()` is True for `é`. The R2-key family
(`script_processor`, `blog_poller`) strips them via regex. They name different things
— article files versus episode keys — and a test pins the difference.

**`show_notes._find_article_file` resolves through the same cascade**, so delivery,
the Exa trigger, and show notes agree on the index tiers by construction, and their
filesystem tiers now enforce the same anchoring and uniqueness rules. Its fallback is
**permanent, not legacy**: `show_notes` is shared with FP Digest, and `fp_collector`
writes no `headline_index.json` at all, so for every FP work dir that path is the
only one. `show_notes._headlines_match` is a separate, lower-stakes word-overlap join
(it filters show notes by coverage, never selects prompt text) and is intentionally
left alone.

Two cautions. It is labeled **script stage** because TTS and publish happen on a
later consumer loop iteration — the report says nothing about whether an episode
shipped. And severity is always `info`: thresholds are deliberately unset until
`run-stats.jsonl` has real history (`my-podcasts-3qs`), because
`include_in_episode` measured 4-5 on every one of the last 10 runs, so any
guessed threshold fires on normal days.

Work dirs live under `/tmp` by default; `MY_PODCASTS_WORK_DIR_BASE` overrides
the base (used by tests so the suite does not litter the host's `/tmp`).

## FP Digest Pipeline

Daily foreign policy podcast. Fully automated, no human-in-the-loop.

**Sources (all read from persistent caches with adaptive lookback):**
- antiwar.com homepage (~49 curated external links across 13 regions)
- 3 antiwar.com RSS feeds + Caitlin Johnstone feed
- Semafor RSS — articles with `Routing: fp` or `Routing: both` (classified by Gemini at cache sync time)
- Routed FP links from The Rundown (via `/persist/my-podcasts/fp-routed-links/`)

**RSS full text (`my-podcasts-tgb`, implemented on the `fp-rss-fulltext` worktree; not
yet merged or deployed).** antiwar.com's three RSS feeds ship teasers, not articles:
across the 11 RSS-sourced directives selected in real work dirs the body is 331-382
chars (median 361), and across the full 1633-file antiwar cache no body reaches 1000
chars (max 454). The full-text `caitlinjohnstone` feed bottoms out at 767 chars — a gap
with no overlap. `fp_collector.collect_fp_artifacts` (Phase 2) exploits that gap:
`_should_fetch_full_text` re-fetches, via `trafilatura` (`favor_precision=True`), any
in-window RSS body under 600 chars, newest-first, capped at 40 fetches per run with a
1.0s delay between requests. This runs at **collection** time, before the editor call,
so no directive→article join is involved (`my-podcasts-wfh` is untouched by it) and
nothing lands in the 180-day persistent cache.

**The excerpt is the floor, not a default.** Fetched text replaces the excerpt only
when `len(fetched) > len(excerpt)`, so an empty extraction, an HTTP error, or a paywall
stub degrades to exactly what shipped before and never drops a story.
`work_dir/rss_fetch.json` is written unconditionally (even with no cache dir), but
it holds entries — `excerpt_chars`/`fetched_chars`/`upgraded`/`reused` — only for
candidates that passed the gate and the cap; a light day legitimately produces zero
entries in a file that still exists. This is the only visibility this feature has,
since FP has no funnel report the way The Rundown does.

**Retries reuse a prior fetch instead of re-requesting.** Collection re-runs from the
top on every retry (`collection_done.json` is written last), and `MAX_RETRY_FAILURES`
is 51 (`pipeline/db.py:43`) — so without reuse, a persistently-failing editor could turn
~17 real fetches/day into ~850 against a small nonprofit's site. `_prior_fetched_body`
reuses a work-dir article body already longer than the cache excerpt; a body still at
excerpt length means the prior attempt's fetch failed and gets retried.

**Measured against the real production cache on 2026-08-18** (temp work dir, real
network fetches — not a deployed run): 11/11 candidate articles upgraded, excerpt
median 365 chars -> fetched median 1801 chars (5.4x median gain), and a retry replay
against the same work dir with the network severed made 0 fetches and reused all 11
bodies byte-identical. This is evidence from production *data*, not a production *run*
— the consumer has not been restarted and this code has not been deployed.

**Flow:**
1. Systemd timer triggers daily at 4:30 AM ET (08:30 UTC)
2. `fp_collector.py` reads homepage articles, RSS articles, Semafor FP articles from persistent caches (with adaptive lookback window) + routed Levine FP links
4. `fp_editor.py` (Gemini Flash-Lite) triages into 3-5 themes, selects 8-12 stories
5. Exa enrichment for paywalled articles
6. `fp_writer.py` generates script with one model call (`report_engine` → `llm_client`)
7. `fp_processor.py` runs TTS + publishes to R2

**Key modules:**
- `pipeline/fp_homepage_scraper.py` — antiwar.com homepage parser
- `pipeline/fp_editor.py` — story triage and theme identification
- `pipeline/fp_collector.py` — multi-source collection orchestrator (homepage, RSS, Semafor, routed links)
- `pipeline/fp_writer.py` — script generation (one model call)
- `pipeline/fp_processor.py` — TTS + publish
- `pipeline/rss_sources.py` — RSS source definitions, Semafor category routing (legacy fallback)
- `pipeline/source_cache.py` — Persistent cache sync for all sources

**CLI:** `uv run python -m pipeline fp-digest [--date YYYY-MM-DD] [--dry-run [--lookback N]]` — enqueue-only, same as The Rundown. See "Daily Job Execution Model".

## Daily Job Execution Model

**The daily CLI enqueues; the consumer executes. There is exactly one executor.**

`python -m pipeline the-rundown` (and `fp-digest`) inserts a pending job row,
prints the job id, and exits in well under a second. The long-lived
`my-podcasts-consumer` picks it up within ~10s and runs collection, the writer,
TTS, and publish.

It did not always work this way, and the history is the reason for the rule.
The CLI used to run the whole pipeline inline while holding the row at
`status='pending'` — so the consumer, which polls that status with no claim,
started a *second* pipeline on the same job ~10s later. Two TTS renders, two
PUTs to one `r2_key`, two `episodes` rows: the feed carried two items for one
day and the stale one declared the wrong length. That produced 16 duplicated
keys across 9 weekdays before it was fixed by deleting the inline path
(`my-podcasts-78b`).

Consequences worth knowing:

- **A green timer unit means "enqueued", not "published."** The unit finishes in
  seconds now. Two alerts cover the gap: an enqueue-time audit (each run checks
  whether any *earlier* run is still `pending`/`errored` and alerts if so) and a
  retry-exhaustion alert from the consumer.
- **`--lookback` applies to `--dry-run` only** and is a hard error otherwise —
  the consumer computes the window itself via `_compute_lookback`. It errors
  rather than being ignored, deliberately.
- **`--dry-run` still runs collection and generation inline** and touches no DB.
- **Re-running an already-`completed` date is not supported.** The command
  reports `status=completed` and does nothing. An `errored` date reports
  `status=errored` and tells you to `jobs reset`, because the consumer only
  executes `pending` rows.
- **Never run a second consumer by hand.** It reintroduces exactly this race.
- **Manual publish while the consumer is down:** `--dry-run`, then
  `publish-script`, then **`jobs complete --feed <slug> --date <date>`**.
  `publish-script` does not touch the job row, so skipping the last step leaves
  it `pending` and the returning consumer publishes a duplicate.

**Accepted tradeoff:** the old inline run was accidental redundancy — it
published even when the consumer was dead. Now a dead consumer means no
episode. That is accepted because `Restart=on-failure` covers crashes, a dead
consumer also stops the email-driven feeds so it gets noticed, and the
"redundancy" was corrupting a shared work dir anyway. The honest gap: the
enqueue-time audit only runs at the *next* weekday 04:30, so a consumer that
dies Friday morning yields no episode and no alert until Monday (~72h).

## Gemini account quota and the daily jobs

Gemini 402 (prepayment credits depleted) and 429 (quota) are account-wide. On 2026-10-20 a 402 hit every Gemini user at once; the daily jobs failed badly, and this is how they behave now (`my-podcasts-6fk`, `qd5`):

- **An editor failure fails the job.** `generate_rundown_research_plan` and `generate_fp_research_plan` raise `RuntimeError("<Rundown|FP> editor: Gemini call failed: <type>: <msg>")` chained from the SDK error, and also raise when the reply does not parse into a plan. They used to swallow every exception into an empty plan, which the collector persisted as `plan.json` + `collection_done.json`, so **every retry reused the poisoned plan** (the Rundown writer then refused each time for ~12 h; FP Digest published an invented "thin news day" episode, bead `qd5`, 2026-05-26). Only "no API key" and "no headlines" still return the empty plan. The collectors write `plan.json` and `collection_done.json` only after the editor returns, so a raise leaves neither and **the retry re-collects and re-asks Gemini**.
- **FP writer guard.** `generate_fp_script` raises `FP digest writer refused: no theme has any article text` before any model call, the twin of the Rundown's zero-sections guard. It checks the themes the prompt renders, so text filed under an orphan theme (`98p`, still open) counts as empty.
- **At most one alert per 6 h (a 402 after a 429 warning always alerts).** The consumer's failure handlers call `gemini_quota.alert_account_quota` after recording the failure. A 402 sends an `error` alert ("billing error ... Check AI Studio billing"), a 429 a `warning`; both name the job ("The Rundown"/"FP Digest"). At most one per 6 h per process, across both feeds, except that a 402 always alerts when the latched alert was a 429 (a passing rate limit must not mute a depleted balance); the latch stores the code with the time and is not reset by a success. A delivered (`True`) or possibly-delivered (`"timeout"`) alert arms the suppression, `False`/`"dropped"` leave it unarmed. A restart clears it (at most one extra alert). It never raises into the failure handler.
- **No deferral, no restart.** Unlike podcast reports the job is charged a normal failure and retries on the usual 1m/2m/4m/8m/15m backoff within the ~12 h budget, so fixing billing needs no restart: the next retry just works. If the budget ran out first (`errored`), use `jobs reset` (see `.agents/skills/resetting-errored-daily-jobs/SKILL.md`).
- **Work dirs poisoned before this deploy.** `jobs reset` deliberately keeps collection, so a job whose empty `plan.json` + `collection_done.json` were written by the old code is *still reused*. For such a job, `jobs reset` **and** delete that work dir's `plan.json` (`/tmp/the-rundown-<job_id>/` or `/tmp/fp-digest-<job_id>/`; `MY_PODCASTS_WORK_DIR_BASE` overrides `/tmp`) so collection and the editor rerun. Deleting `plan.json` and `collection_done.json` is also how to force a recollection after a writer refusal: those refusals (`no section/theme has any article text`) come from a persisted plan that every retry reuses, so retrying cannot fix them and the only alert is the give-up alert at ~12 h.
- **Rundown retries reuse the Levine fetch.** Because a Gemini outage now re-runs collection on every retry, the Rundown collector writes `work_dir/levine_fetch.json` (atomic, keyed by raw URL, before the editor runs) and reuses it: `live`, `paywalled` and `http_error` links cost no resolve or fetch on a retry (`http_error`, the dominant production tier since publishers answer bots with 403/404, is a definite answer; the stored entry carries `http_status`). Only transient outcomes are re-fetched: `fetch_error` (connection/timeout/DNS) and an `http_error` with status 429 or 5xx; an `http_error` with no recorded status counts as a definite answer. A redirect that already resolved (`resolved_url` differs from the raw URL) is never re-resolved, even for a re-fetched link; one that stayed equal to the raw URL looks like a failed HEAD and is re-resolved. A changed headline or an unreadable file triggers a fresh fetch, and dedup against prior episodes still applies to the reused URL. Deleting the file forces a fresh fetch. (FP Digest has the equivalent `_prior_fetched_body` reuse for its RSS text.)

## Content Routing

Foreign policy content is exclusively routed to FP Digest, not The Rundown:

- **The Rundown editor** classifies each link with `is_foreign_policy: bool`
- FP-flagged links are written to `/persist/my-podcasts/fp-routed-links/{date}-{job_id}.json`
- FP Digest collector reads routed files within the lookback window
- **Semafor** articles are classified by Gemini Flash-Lite at cache sync time via a `Routing:` header (`fp`, `th`, `both`, or `skip`). Legacy cache files without `Routing:` fall back to category-based routing via `categorize_semafor_article()`. A file whose classification failed (Gemini outage, 402, a model that skipped its index) is left at `Routing: __PENDING__` — **no `both` is invented** — and both readers resolve it through `rss_sources.semafor_routing`, which falls back to the category guess, so the article still reaches the right podcast instead of being dropped by both. The next `sync-sources` (twice a day) reclassifies pending files whose filename date is within the last 14 days (`unknown-` files and older ones keep the category fallback). Files already stamped `both` by the old failure path (e.g. the 2026-10-20 sync) are **not** migrated
- Routed link files are cleaned up after 7 days

## Source Caching

All external sources are cached to persistent storage by the `sync-sources` timer, which runs **twice daily, at 4:00 AM and 8:00 PM ET**. Podcasts read from caches instead of fetching live, with an adaptive lookback window based on days since the last episode (min 2, max 14 days).

**Caches:**
- Zvi: `/persist/my-podcasts/zvi-cache/` (also synced on-demand by The Rundown collector)
- Semafor: `/persist/my-podcasts/semafor-cache/`
- Antiwar RSS: `/persist/my-podcasts/antiwar-rss-cache/`
- Antiwar Homepage: `/persist/my-podcasts/antiwar-homepage-cache/`

All caches use 180-day retention (cleaned up by `_cleanup_old_work_dirs` in consumer). Files are markdown with metadata headers (URL, Published, Source, Category/Region). Semafor cache files also include a `Routing:` header (`fp`, `th`, `both`, or `skip`) set by Gemini Flash-Lite at sync time; a file whose classification failed holds `Routing: __PENDING__` until a later sync within 14 days answers it, and readers treat pending as "route by category" (see "Content Routing").

**Key module:** `pipeline/source_cache.py` — `sync_semafor_cache`, `sync_antiwar_rss_cache`, `sync_antiwar_homepage_cache`

**CLI:** `uv run python -m pipeline sync-sources`

**Timer:** `sync-sources.timer` — **twice daily**, 4:00 AM and 8:00 PM ET (two `OnCalendar` lines, `Persistent=true`, `RandomizedDelaySec=5min`). Docs previously said "daily at 4:00 AM"; a next-elapse of ~20:04 is correct, not drift.

**Adaptive lookback:** `pipeline/db.py:days_since_last_episode()` queries the latest episode date per feed. `pipeline/consumer.py:_compute_lookback()` computes `min(max(2, days_since + 1), 14)`.

## Blog Polling

WordPress and other blog sources are polled via RSS for new posts. Each new post is adapted for audio (via Gemini Flash), converted to speech, and published as a standalone episode.

**Polling interval:** Every 6 hours (inside the consumer loop)

**CLI:** `uv run python -m pipeline poll-blogs [--dry-run]`

**Sources:**
- Scott Aaronson / Shtetl-Optimized: `https://scottaaronson.blog/?feed=rss2` -> feed slug `aaronson`

**Key module:** `pipeline/blog_poller.py` -- RSS fetch, AI adaptation, TTS + publish

**Source definitions:** `pipeline/blog_sources.py` -- `BlogSource` dataclass, `BLOG_SOURCES` tuple

## One-Off Episodes (Source Adapters)

Turn any supported source URL (Substack post, arXiv paper, ...) into a one-off episode via the generic `episode` command. The command resolves the URL through a source-adapter registry into a normalized `Document`, then either generates a spoken **report** (briefing, default) or a faithful **read** (full reading via Gemini adaptation). Manual/operator-run, not automated. This **replaces** the old `substack` command — Substack URLs and bare numeric Substack post ids are auto-detected and routed to the substack adapter.

**CLI:** `uv run python -m pipeline episode --url <url-or-id> [--source {arxiv,substack}] --mode {report|read} --feed-slug <slug> [--style {interview,paper}] [--title ...] [--voice VOICE] [--category ...] [--date YYYY-MM-DD] [--script-file PATH] [--dry-run]`

**Adapter model:** `pipeline/sources.py:resolve_document(url, source=None)` dispatches to the first adapter whose `matches(url)` returns True (or to an explicitly forced `--source`). Each adapter returns a `pipeline/document.py:Document` carrying `report_text`, `read_html`, `style`, `byline`, `default_category`, etc.
- **substack adapter** (`pipeline/substack.py`): style `interview`, **read supported**, default category `Technology`. Ingests via the Substack JSON API (numeric id, short link `.../p-<id>`, or canonical slug URL `.../p/<slug>`); paywalled/empty posts rejected. Auto-matches `substack.com`, `/p/`, `/p-`, `.dwarkesh.com`, and bare numeric ids.
- **arXiv adapter** (`pipeline/arxiv.py`): style `paper`, **report-only** (`read_html=None`; `--mode read` errors), default category `Science`. Metadata via the arXiv Atom API using the **versioned** id derived from the Atom entry; body via the `/html` LaTeXML rendering (drops references/math/image bodies and footnotes, collapses figures/tables to their captions). Auto-matches `arxiv.org` hosts and bare/`arXiv:`-prefixed modern ids.

**Report writer:** `pipeline/report_writer.py:generate_report(body, subject, style, byline)` selects a prompt by `style` (`interview` vs `paper`); `--style` overrides the source default. Delegates its model-call mechanics to `pipeline/report_engine.py` (900s timeout, rejects empty output). Note it passes no `min_chars`, so unlike the transcript path it has no script-length floor — one-off episodes are operator-reviewed.

**Publishing a reviewed script:** `--script-file PATH` publishes a pre-written script verbatim, skipping generation. Metadata (title prefix, source `<link>`, show notes) still comes from the resolved `Document`. This is the first-class version of the dry-run-then-publish workflow: review the `--dry-run` artifact, then publish that exact text with `--script-file`.

**Key modules:**
- `pipeline/sources.py` — adapter registry (`Adapter`, `ADAPTERS`) + `resolve_document` dispatch
- `pipeline/document.py` — `Document` model (`byline`, `default_category`, `style`, `report_text`, `read_html`, ...)
- `pipeline/arxiv.py` — arXiv adapter (`matches`, `parse_arxiv_id`, `resolve`)
- `pipeline/substack.py` — `resolve_post` (Substack API), `html_to_clean_text` (HTML normalization)
- `pipeline/report_writer.py` — style-keyed report writer (interview + paper, with byline)
- Read mode reuses `pipeline/blog_poller.py:adapt_for_audio` (Gemini); publishes via `pipeline/script_processor.py:publish_script` (extended with `source_url`)

## Spoken Title Prelude

Per-article episodes open their audio by speaking the episode title. Before this
existed, no feed did — the TTS input was the body or the generated script and
nothing else, and `episode_title` only ever reached the DB row. Matt Levine's
feed looked like an exception; it is not. Verified against three archived
emails, the cleaned Levine body opens with `Money Stuff\n\nView in browser
Subscribe to Bloomberg.com...` and the actual headline **appears nowhere in the
body**.

**Key module:** `pipeline/title_prelude.py` — a leaf (imports only `re`, nothing
from `pipeline`, like `article_resolver.py`). `spoken_title` strips the **first**
ISO date (`2026-08-17 - Money Stuff - Foo` -> `Money Stuff: Foo`; only the first,
so a second date-shaped substring is treated as real title content) and turns
remaining ` - ` into `: `. `prepend_title` adds `"<title>.\n\n"`, skipping when
the title is empty or the body already opens by stating it.

**Call sites — TTS input only.** The prelude never enters an archived or
published script artifact, which is exactly what makes it idempotent: every path
rebuilds its TTS input in a tempdir from an in-memory string, and retries
re-parse the raw email or reread `script.txt`, neither of which carries a
prelude.

| Path | Detail |
|---|---|
| `pipeline/processor.py` | email feeds. Sits after `maybe_rewrite_transcript`, so a transcript report speaks its final `Report: ` title |
| `pipeline/script_processor.py` | `publish_script`, via `apply_title_prelude`, **after** `strip_markdown_for_tts` |
| `pipeline/__main__.py` | the `publish-script --dry-run` TTS reimplementation, via the same helper so the two cannot drift |
| `pipeline/blog_poller.py` | passes **`post.title`**, not `episode_title` — the latter is `"Aug 22 - <title>"`, a bookkeeping prefix that must never be spoken |

**The Rundown and FP Digest are excluded, and the exclusion is enforced in
code.** Their writer prompts already produce a self-announcing opening ("Good
morning. It is Wednesday... your daily foreign policy briefing"), so a prelude
would double it. Their own processors never call `publish_script`, but the
documented consumer-down recovery does — hence `_NO_PRELUDE_FEEDS` in
`script_processor.py`, which sources its slugs from each processor's `FEED_SLUG`
rather than re-literaling them.

That guard covers the `publish_script` paths only, not the email path, which
calls `prepend_title` directly. `presets.py` does make both slugs email-routable
by route tag, so an email routed to one of them would get a prelude. Nothing
sends such email today, and it is arguably the right behavior anyway — an
arbitrary email body is not a self-announcing writer script.

**Dedupe compares token lists, not `startswith`.** A raw prefix match on
normalized text matches a partial final token: the real title `Better than gold`
would be suppressed by a body opening "Better than golden retrievers...".
Note the guard has no known beneficiary today — it will not fire on Levine
(headline absent from the body) and the `general` feed has zero episodes. It is
cheap insurance, not a measured need.

**Design doc:** `docs/plans/2026-08-23-tts-title-prelude-design.md`.

## Substack Audience/Paywall Gate (and the ACX feed)

The email path applies each preset's `gate` (`pipeline/email_gate.py`, a stdlib-only leaf; rules in `NewsletterPreset.gate` in `pipeline/presets.py`) after body cleaning and **before any paid work** (transcript report, TTS). A refused email returns `processor.SkippedEmail`: nothing is rendered or published, the email is marked processed (the queue acks it, a redelivery is a no-op, the raw `.eml` stays in R2), and the reason is printed to the consumer log (`Skipped email <key> (<feed>, '<subject>'): <reason>`). `python -m pipeline process` exits 1 on a skip.

| feed | rules |
|---|---|
| `acx` | `X-Mailgun-Variables` must say `category=post`, `post_type=newsletter`, `post_audience` in `only_paid`/`founding`; no paywall preview; cleaned body >= 200 words; subject not `^(Hidden )?Open Thread` |
| `silver`, `chinatalk` | no paywall preview only (decision J3, 2026-12-01): free posts, short posts and emails without the header still publish |
| everything else | ungated |

- **Paywall preview** = the decoded HTML contains exactly `data-component-name="Paywall"` (closing quote included). The full paid ACX email "My Antichrist Lecture" carries `data-component-name="PaywallToDOM"`; a prefix match would refuse it (pinned by a test). reading-archive vendors the same marker (`emails.PAYWALL_MARKER`); keep them in step.
- **Order:** the header-only checks (audience, category, post type, subject, paywall marker) run on the raw message **before** `EmailProcessor.parse`, so free ACX posts never reach the parser (it can raise, and a raise means endless redelivery); the word floor runs after body cleaning.
- **Alerts:** only an `acx` email (the one preset with `require_audience`) with a missing/unparseable `X-Mailgun-Variables` alerts (one `warning`, never repeated, since the email is marked processed). Expected skips (a free ACX post, an open thread, a preview) only log.
- **Replay evidence (2026-12-01):** all 279 ACX emails Jonathan exported (`/persist/reading-archive/inbox-eml/`): 80 publish (275-8759 words), 192 open threads, 5 short notes refused (48-181 words: AMA threads, a crowd-wisdom bonus, "Elon Musk Has Purchased Twitter", "Is This Predictive Coding?"), 1 free post; 1 failed to parse until `my-podcasts-ad4.17` ("Obscure Pregnancy Interventions": its `[107]`-style UpToDate citations raised `Footnote 107 not found`; an unmatched pointer is now dropped with a WARNING, and the post passes the gate at 9801 words). All 261 silver/chinatalk emails in R2 `inbox/raw/`: 16 previews refused (13 silver, 3 chinatalk, all `only_paid`), 0 full posts refused.

**ACX** (`acx`): routed by sender `astralcodexten@substack.com` in `workers/email-ingest` (since 2026-02-20 ACX mail is addressed `To: newsletters@mohrbacher.dev`, so it reaches the worker, which dropped it at the sender allowlist until this change; earlier mail went straight to Gmail). Paid posts only, because the free ones already reach Jonathan as Scott's own human-voiced podcast. `AcxAdapter` (a `SubstackAdapter`) also drops the opening `[RELATED: ...]` link line some posts start with: Gemini skipped it in 2 of 2 auditions (`second_omission`), and with it removed the same essay passed (`/persist/my-podcasts/tts-eval/acx-2026-12-01-*`). Voice Gemini `Iapetus`, fallback OpenAI `sage`. Past paid essays are backfilled from exported `.eml` files with `uv run python -m pipeline process --input-file <eml> --route-tag acx` (bead `my-podcasts-ad4.13`); export `GEMINI_API_KEY` (and `OPENAI_API_KEY`, `R2_*`) first or every episode silently renders in the `sage` fallback, and note `process` does not dedupe, so a rerun republishes. **A wrongly skipped email cannot be republished through `process`** (it runs the same gate); recovery is `--dry-run`-free manual work: render the cleaned text with `publish-script`. **Deploy order:** the consumer must run this code before the worker routes ACX (an old consumer resolves tag `acx` to `general`, ungated, and would publish every free post); roll back in reverse. Design: `~/projects/reading-archive/docs/plans/2026-12-01-reading-archive-design.md` (D3).

## Transcript Report Path

Several newsletters occasionally ship the verbatim transcript of a podcast conversation as the email body — 60-80 minutes of narration nobody asked for. For a *confirmed* transcript, the pipeline replaces the TTS body with an AI-written spoken briefing about the conversation and prefixes the episode title with "Report: ". Essays are read normally.

**Registered feeds:** `chinatalk`, `yglesias` (Matt Yglesias's *The Argument* with Jerusalem Demsas, including one-off live events with guests), and `silver` (Silver Bulletin conversations between Nate Silver's team and a guest). Registering a feed is a one-line addition to `TRANSCRIPT_FEEDS` in `pipeline/transcript_report.py` plus a prompt constant — there is no per-feed module. **The `yglesias` email path is dormant for The Argument** since Slow Boring stopped cross-posting after 2026-09-24; its reports now come from the audio path (see "Podcast Audio Reports (The Argument)"). The registration stays for any live-event transcript that still arrives by email.

**Detection:** `pipeline/transcript_detect.looks_like_transcript` — deterministic and content-only. It counts line-start speaker labels and fires only when at least two distinct speakers each take five or more turns. No LLM call, so detection never depends on a remote API: the previous Gemini classifier silently returned NO during a 2026-05-26 endpoint outage and shipped an 80-minute transcript as a literal read. It also survives Substack footer/boilerplate changes, which a marker-based detector did not (it missed yglesias live-event posts entirely).

**Generation:** `pipeline/transcript_report.generate_report` selects the prompt by feed slug and delegates the model-call mechanics to `pipeline/report_engine.py` (900-second timeout). Prompts are **separate string constants** specifically so an edit aimed at one feed cannot reach another — that is the only shared-blast-radius risk the single-module design creates, and constants contain it.

**Wiring:** `pipeline/transcript_report.maybe_rewrite_transcript` is called once from `pipeline/processor.process_email_bytes`, after body cleaning and before TTS.

**Failure mode: re-raise, not fall back.** For a confirmed transcript, a generation failure is logged and re-raised. It propagates out of `process_email_bytes`, the consumer leaves the queue message unacked, and the email is reprocessed on redelivery. A listener gets no episode rather than a 75-minute literal read. (This file previously claimed the yglesias path "fails safe: any exception falls back to the standard reading." That was never true of the code — do not restore it.) The honest gap: the email path has no failure counter or backoff, so a deterministically-failing body redelivers indefinitely. Tracked as a bead.

**Refusals at the publish boundary.** `report_engine.parse_report` rejects an empty script, a script below `min_chars` (**2000** for transcript reports, 500 for the daily writers, unset for the operator-reviewed one-off path), any script with leaked `<script>`/`<summary>`/`<covered>` markup, and — when the caller passes `require_tags=True` — a reply carrying no `<script>` tag at all. Emptiness alone is the wrong test: on 2026-08-18 an FP Digest episode shipped as a 2636-byte mp3 because a 3-character `...` placeholder is not empty. `report_engine.extract_script` also picks the **longest** `<script>` block and recovers an unclosed final one, so a planning placeholder or a mangled closing tag cannot become the episode.

`require_tags` exists because the no-tag fallback is **not** a safety net. It returns essentially the raw reply with the `<summary>` block and stray tags stripped — measured at 6522 chars in, 6521 out. Cosmetic. So the model's own *reasoning* gets narrated as the episode, and no `min_chars` floor can catch it because raw output is long. Every automated publish path (both daily writers, the transcript path) passes `require_tags=True`. `report_writer` deliberately does not: those episodes are operator-reviewed before shipping, so a human is the guard.

**`require_tags` asks whether a script was *delimited*, not whether the tag is mentioned.** The naive substring version of this check shipped and was broken by adversarial review within the hour: a reply reading `…I need to produce a <script> tag now. Let me think. <3300 chars of reasoning>` satisfies "contains `<script>`", then falls into `extract_script`'s unclosed-tail branch and returns the reasoning itself — clean of markup, far above any floor, published. `_has_trustworthy_script_markup` therefore requires positive evidence: a well-formed `<script>…</script>` pair, **or** a trailing unclosed tag ending in a *mangled* close (`</scrip>`, the `ne0` shape). It is a disjunction on purpose — demanding a well-formed `</script>` would re-break `ne0` recovery, which is the entire reason the unclosed-tail branch exists.

**Raw-output persistence is atomic** (`report_engine.persist_raw_output`: write `.tmp`, then `os.replace`). The daily writers persist the model's reply before parsing so a retry can skip a 900-second regeneration, which makes that file an *input* to a later run. A plain `write_text` truncated mid-`<script>` yields, on the next retry, a clean-looking **half script** that passes every refusal — 3072 chars of real episode text ending mid-sentence, shipped silently. An empty file self-heals loudly; a half-written one does not, which is backwards. Deploying this pipeline is a `systemctl restart` of the very process doing the write, so the trigger is routine rather than exotic.

**Silver detector evidence.** The false-positive cost here is silent and severe — a real essay replaced by an AI summary and shipped with no alarm — so detector safety on `silver` was measured rather than assumed. All 57 archived Silver Bulletin emails were replayed from R2 through the real email path (`EmailProcessor` → `SubstackAdapter.clean_body` → the detector): **4 transcripts, 53 essays, zero false positives.** The archive includes the shapes most likely to misfire — the SBSQ subscriber-questions mailbag (the speaker-turn regex does match a bare `Q:`), poll and ranking tables (`Texas:`, `Ohio:`), and multi-part posts (`Part II:`) — and none fired. Three of those real bodies are pinned as fixtures in `pipeline/fixtures/silver_*.txt`. Note that a Silver transcript post opens with the author's own essay at 4-11% of the body, so one report covers the whole post; and that the 2026-04-29 transcript has no Nate Silver in it, which is why the prompt takes participants from the transcript.

**Design doc:** `docs/plans/2026-08-18-silver-transcript-report-design.md`.

## Podcast Audio Reports (The Argument)

Turns each new episode of *The Argument* into a "Report: ..." spoken briefing on the `yglesias` feed, **from the public audio**. Fully automated; the consumer discovers, runs and publishes. Design: `docs/plans/2026-10-18-argument-audio-report-design.md`; plans: `docs/plans/2026-10-18-argument-audio-report.md` (Phase 1, pure pipeline + pilot) and `...-phase2.md` (queue, executor, CLI); pilot measurements: `docs/plans/2026-10-18-argument-audio-report-pilot.md`.

**Why.** Slow Boring stopped cross-posting The Argument's transcripts after 2026-09-24, so the email transcript path (see "Transcript Report Path") went quiet. The official transcript is paid-only and is deliberately not bypassed. The audio is public: `https://audioboom.com/channels/5173020.rss`. Output goes to the existing feed `https://podcast.mohrbacher.dev/feeds/yglesias.xml`; there is no new subscription URL.

**Flow.**
1. **Discovery**, every 6 hours inside the consumer (`podcast_poller.discover`, its own clock, not `_last_blog_poll`): fetch the RSS (`podcast_report.fetch_feed_xml`, bounded over the **whole exchange**: see "Feed fetch bounds" below; a breach raises `FeedFetchError`, an `httpx.HTTPError`, so the poller records a failed tick and the CLI prints a clean error), admit every item with `since <= pub_date <= now` (`PodcastSource.since` = 2026-10-16, so nothing older is auto-admitted) as a `pending` row in `podcast_episodes`. Keyed by RSS **guid**, never the enclosure URL (audioboom's carries mutable tracking params). A future-dated item is refused.
2. **Executor**, once per consumer loop iteration (`_podcast_tick` → `podcast_executor.run_one_podcast_episode`): picks the oldest-published `pending` row whose `next_attempt_at` has arrived, claims it (`in_progress`), validates the frozen identity (`podcast_publish.validate_identity`; any difference is an `identity drift` failure, before any work), and **reconciles before the child**: if the row's `r2_key` already has an `episodes` row (an earlier attempt published but could not record completion, or its feed upload failed), only the feeds are regenerated/uploaded, the job completes (`publish: "reconciled"`) and **the child never runs**. Otherwise it runs a **killable `spawn` child** (`podcast_child`) that does download → Gemini transcription in ~10-minute pieces → report writer (one model call, `llm_client`) → **TTS render to `work_dir/episode.mp3`** (`podcast_report.run_episode_to_audio`), all under one **30-minute wall-clock deadline** (`CHILD_DEADLINE_S = 1800`; pilot: ~4.5 min for transcription + writer on an 80-85 min episode, writer timeout 900 s; the render is a Gemini phase of at most 360 s plus reap, omission clips (<= 60 s) and an alert wait (<= 12 s), plus an OpenAI render of a ~1700-word script, ~1-2 min, only on a fallback; completed rows took 300-472 s in all). The deadline is a `kill()` from the parent because the Gemini SDK, the model API and the OpenAI TTS client can all trickle bytes forever; the child work (download, ASR, writer, render) cannot stall the single-threaded consumer. The parent-side R2 upload and feed regeneration still can (see Accepted gaps).
3. **The child renders exactly what `publish_script` would.** It builds the TTS text with `script_processor.build_tts_text` (the helper `publish_script` itself uses: markdown stripped, then the spoken-title prelude), renders with `tts.render_episode(..., tts.resolve_render_config("yglesias"), ..., episode_id=<slug>)` into `episode.mp3.tmp`, then `os.replace`s it to `episode.mp3`. Its ok result carries `audio_sha256`, `audio_bytes` and `tts_text_sha256`, and the parent re-checks `episode.mp3` against them (present, non-empty, size and sha256) as well as `script.txt`. `episode.mp3` is deleted at the start of every child run (parent and runner both), and again if the render fails, so a failed render can never publish old audio. The render cache (14 days, keyed by text) means a retry replays the audio instead of re-buying it. `yglesias` is a Gemini feed (Sulafat, fallback shimmer), so the render spawns the Gemini phase's own child from inside this one: **the podcast child must stay non-daemonic** (`daemon=False` in `podcast_child._make_process`; a daemonic process may not have children, and every report would fall back with `spawn_failed`). Tests pin both the flag and the real nesting. The child's ok result and `stats_json` carry `tts_rendered` and `tts_fallback_reason`, because a fallback alert sent from the child is lost if its 12 s wait ends `timeout`/`dropped` when the child exits.
4. **Publish runs in the parent** (`podcast_publish`) and never renders: `publish_script(prerendered_audio=work_dir/"episode.mp3")` skips TTS and uploads that file (refused if it is missing or empty); everything else (identity, upload, ffprobe duration, `episodes` insert, feed regeneration, archive) is the normal path. `publish_script` is not idempotent, so publish still **reconciles** if the row got committed meanwhile. Identity (title, date, slug, `r2_key`) is computed once at admission and stored on the row.
5. On success the row is `completed`, `stats_json` is filled, and `audio.mp3` and `episode.mp3` are deleted.

**Modules.**
- `pipeline/podcast_sources.py` — `PodcastSource` registry (`argument`: feed `yglesias`, hosts, `since`)
- `pipeline/podcast_feed.py` — RSS → `PodcastItem` (guid, title, link, `pub_date`, duration, enclosure, description); `eligible_items`
- `pipeline/podcast_download.py` — enclosure download (skips an existing `audio.mp3`)
- `pipeline/podcast_transcribe.py` — ffmpeg decode, ~600 s pieces, Gemini (`gemini-3.8-flash`) speaker-labelled ASR, per-piece checkpoints, duration/words-per-minute refusals; a piece that ends `asr_blocked` is split in half and retried, and a blocked edge ad may be skipped (see "Blocked pieces are split")
- `pipeline/podcast_writer.py` — writer via `report_engine` (`fetch_report_text` + `parse_report`); raw reply persisted atomically, keyed by a hash of the full instruction; prompt in `transcript_report.py` (`build_audio_report_instruction`)
- `pipeline/podcast_report.py` — `run_episode_to_script` (one episode into a work dir; what `dry-run` runs, no render), `run_episode_to_audio` (that plus the TTS render; the production child's runner), `fetch_feed_xml` (bounded), `dry-run` helpers
- `pipeline/podcast_child.py` — killable child + `scrub_detail` (strips URL query strings from anything stored or alerted)
- `pipeline/podcast_jobs.py` — `podcast_identity`, `admit_item`, `work_dir_for`, `item_from_row`
- `pipeline/podcast_publish.py` — `validate_identity`, `reconcile_committed`, publish of the child's `episode.mp3`, show notes
- `pipeline/podcast_poller.py` — discovery + health alerts; `pipeline/podcast_executor.py` — one-job executor, stats, alerts
- `pipeline/db.py` — `podcast_episodes`, `podcast_source_health` and the `*_podcast_*` methods; `pipeline/consumer.py` — `_podcast_tick`, `_recover_podcast_episodes`; `pipeline/__main__.py` — `podcast-report` group

**Blocked pieces are split, and a blocked edge ad is skipped (`my-podcasts-bw3`).** Gemini sometimes refuses an audio span outright (`no candidates (block_reason=OTHER)`, reason `asr_blocked`). On 2026-10-20 the same 600 s piece blocked 7/7 times, its first 300 s half blocked and the second passed, every 120 s slice of it passed, and the same pattern held on a second episode (3 of 4 backfill episodes failed at piece 0), while a pilot download of the same episode with different dynamically inserted ads passed whole. So after the usual 3 attempts, `transcribe_episode` halves that piece's PCM at a quiet point (`split_pcm`, target = half) and transcribes each half the same way, recursively, **until a span cannot be halved into two sub-pieces of at least `MIN_SPLIT_S` = 30 s** (a span under 60 s, or whose quiet-point cut would leave a half under 30 s, is the *floor leaf*; a span just over 60 s cuts mid-way, and a short span narrows the quiet-point search so both halves stay at or over the floor). Only `asr_blocked` splits; every other error is unchanged. Sub-pieces use the piece's own prompt (`piece N of M`); the first gets the piece's normal context, each later one the previous sub-piece's tail and the speakers so far. The piece keeps one checkpoint (same key) holding the combined text (sub-texts joined with `\n`), summed tokens, total attempts and a `split` list of `{start_s, end_s, mp3_sha256, bytes, attempts}` (the piece-level `mp3_sha256` of a split piece is a hash of the leaf hashes, not an mp3, and `bytes` is their sum); the manifest piece gains the same `split` (both fields are absent for an unsplit piece, so unblocked runs are byte-identical and existing checkpoints stay valid). **Retries by position:** a sub-piece that can still be halved gets one attempt (no backoff) on `asr_blocked` before splitting further; the top-level piece and a floor leaf get the full 3 attempts with the usual 5 s / 20 s backoff, because a floor leaf has nothing left to try but the same bytes again and blocks are probabilistic (other retryable errors keep 3 tries + backoff everywhere). The word-rate check runs on each transcribed sub-piece and on the combined piece, a non-blocked error inside a sub-piece carries a ` [sub-piece a-b s]` suffix, and a split logs a WARNING. A failure partway through a split piece checkpoints nothing, so a retry re-asks the whole piece (3 blocked attempts) before splitting again.

*Edge-ad skip rule (the sequel).* The split alone was not enough: the Oct 8 and Oct 15 episodes still failed with `blocked sub-piece 0-147s / 0-133s is too short to split further` (under the old 120 s floor). Live 45 s probes put the block inside the first 0-45 s, which is a **geo-targeted (Finnish) dynamically inserted pre-roll ad**, probably music, and it is **probabilistic**: the same Oct 8 0-45 s slice passed in one probe while its 0-147 s span blocked in production, and Oct 15's 0-45 s blocked. So a floor leaf still `asr_blocked` after its 3 attempts is replaced by exactly `[SPONSOR]\n[untranscribed: audio refused by the transcriber]\n[/SPONSOR]` (`SKIPPED_MARKER`; the writer already skips sponsor blocks) instead of failing the episode, **only if** (a) its absolute range lies entirely within the first or the last `AD_EDGE_S` = 120 s of the whole episode audio **and** (b) the episode's total skipped seconds, across every piece and including skips restored from checkpoints, stays at or under `MAX_SKIPPED_S` = 90 s. Anything else still raises `asr_blocked`, and the message names the span and says `skip rule not applied: <why>` (not within the first or last 120 s of the episode, or `N s already skipped + M s would exceed the 90 s skip budget`). An unsplittable top-level piece (under 60 s, so only a very short tail) is not a leaf and still raises as before. A skipped leaf is not rate-checked; the combined piece rate uses the piece duration minus its skipped seconds (the same in the checkpoint-reuse and whole-transcript-reuse checks); it is a closed sponsor block for tracking (no speaker, an open read stays open), is not offered as context to the next sub-piece (the next leaf gets the last *real* text, or the piece's own context when the skip was the first leaf), and carries 0 tokens. **Recorded:** the leaf's `split` entry gains `"skipped": true` (absent otherwise; `_load_checkpoint` accepts only `true`), `transcript.json` gains a top-level `"skipped_s"` (sum, only when > 0, so unblocked manifests are unchanged), each skip logs a WARNING, and `stats_json` gains `asr_skipped_s` (from the manifest; 0 when absent or unreadable). Checkpoint keys, prompts and the policy digest are unchanged, and a checkpoint with a skipped leaf is reused as is (zero calls on a retry, even though a fresh ask might now pass). **Accepted risk:** up to 90 s at the episode edges can be dropped from the report's source, always marked as a sponsor block; what sits there is almost always ads and the intro, but a real cold open or outro line can be lost. A non-zero `asr_skipped_s` is the thing to look at when an episode's report seems to be missing an opening or closing remark.

**State: `podcast_episodes`.** One row per `(source, guid)`; `r2_key` is `UNIQUE`. Columns: `item_json` (frozen admission metadata), `pub_date`, `display_title` (`Report: <UTC date> - The Argument - <title>`), `episode_slug`, `r2_key`, `admitted_via` (`poll`/`enqueue`), `status`, `failure_count`, `last_error` (scrubbed, ≤500 chars), `next_attempt_at`, `stats_json`. Statuses: `pending` (eligible when `next_attempt_at <= now`), `in_progress` (the consumer has it), `completed` (published), `errored` (budget spent or terminal failure; nothing picks it up until `reset`). `podcast_source_health` holds the discovery failure streak. Query it with Python, because the `sqlite3` CLI is not installed:

```bash
uv run python -c "
import sqlite3
c = sqlite3.connect('/persist/my-podcasts/state.sqlite3'); c.row_factory = sqlite3.Row
for r in c.execute('select status, failure_count, next_attempt_at, pub_date, display_title, last_error, stats_json from podcast_episodes order by pub_date desc'):
    print(dict(r))
print([dict(r) for r in c.execute('select * from podcast_source_health')])
"
```

**CLI** (`uv run python -m pipeline podcast-report ...`). Only `dry-run` does any work itself; `enqueue`/`reset` write job rows and the consumer executes them.
- `dry-run --source argument --guid <GUID> [--rss-file F] [--work-dir D] [--no-carry-context]` — download, transcribe and write into a work dir (default `/persist/my-podcasts/podcast-work/dry-run/<source>/<hash>`); publishes nothing, touches no DB/R2/feed. Needs `GEMINI_API_KEY` and the model proxy on 127.0.0.1:3457 answering (checked first). Reruns reuse `audio.mp3` and checkpoints; leave `audio.mp3` in place, because the host inserts ads dynamically and a fresh download is different audio that misses every checkpoint.
- `enqueue --source argument --guid <GUID>` — backfill: admits regardless of `since`, refuses a future-dated item or an `r2_key` collision, no-ops (prints the current status) on an existing row.
- `reset --source argument --guid <GUID>` — `pending`/`errored` → `pending`, `failure_count = 0`, due now. Refuses `completed` and `in_progress`.
- `list [--source argument]` — status, date, failures, title, last error; newest episode first.

```bash
uv run python -m pipeline podcast-report enqueue --source argument --guid audioboom-01a0f39d-75cf-79af-9db5-6192b276aebd
uv run python -m pipeline podcast-report list --source argument
uv run python -m pipeline podcast-report reset --source argument --guid <GUID>
```

**Work dirs.** Production: `/persist/my-podcasts/podcast-work/<source>/<sha256(guid)[:16]>/`; dry runs: `.../podcast-work/dry-run/<source>/<hash>/`. A work dir is bound to one guid by `item.json` (a different guid in the same dir is refused: stage `claim`). Files: `item.json` (written once), `job.json` (parent → child: the item plus `display_title` and `feed_slug`), `acquisition.json` (`{url, downloaded_at, bytes, sha256}` of the actual download), `audio.mp3` (the download; deleted on completion), `episode.mp3` (the rendered report; deleted on completion), `transcript.txt`/`transcript.json` (manifest with durations and per-piece tokens), `pieces/NNNN.json` (checkpoints), `raw_writer_output-<key>.txt` (+ `.rejected.txt` when the parser refused it), `script.txt`, `summary.txt`, `show_notes.md`, `child_stage.json`/`child_result.json`. A retry re-runs the child against the same dir, so only the failed stage is re-paid.

**Retry and terminal policy.** Every failure counts against one budget (except an account-quota error, below): 6 h backoff, the 4th failure → `errored` plus one give-up alert. **Terminal at once** (first failure → `errored`): stage `claim` (work dir owned by another episode — a bug) and a Gemini `TranscriptionError` with HTTP 400 (invalid request/key). A consumer restart that interrupts a running job also counts as a failure (`recover_interrupted_podcast_episodes`, `last_error` "interrupted: ..."; the 4th makes it `errored` and alerts), so **restart the consumer between runs when you can**: check `podcast-report list` for `in_progress` first. A killed or stuck child is a failure like any other (`reason` `deadline`, `child_no_result`, ...).

**Account-quota errors are not charged to the episode (`my-podcasts-qez`).** A child result with code 402 (Gemini prepayment credits depleted) or 429 (rate/quota, after the transcriber's own retries) is account-wide, not the episode's fault (on 2026-10-20 a depleted balance returned 402 on piece 0 of all 4 queued episodes, and each row burned a failure). The executor (`ACCOUNT_QUOTA_CODES`, checked before the terminal-400 rule; a `claim`-stage failure stays terminal) instead **defers** the row (`db.defer_podcast_episode`): back to `pending`, due in 1 h (`QUOTA_PAUSE`), `failure_count` unchanged, `last_error` `deferred: <stage>: <reason>: <detail>`. It also **pauses all podcast work in-process for 1 h**: `run_one_podcast_episode` returns None before selecting any row, so one pass no longer probes every due row (this also delays a row that would only reconcile; rare, at most 1 h). It sends **one alert per streak** (`error` for 402; `warning` for 429, which can be a passing rate limit) and re-alerts at most every 6 h (`QUOTA_REALERT`) while it persists, so a permanent billing problem is loud but never errors a row. The 6 h suppression starts only once an alert is delivered (`True`, or `"timeout"`, which may still land late); a `False`/`"dropped"` result is retried on the next hourly probe. Any child run that finishes without a quota code (success or another failure) ends the streak, so the next quota error alerts immediately. The pause and the alert timer are module state: a consumer restart clears them (at most one extra probe and one extra alert). **To resume after fixing billing, restart the consumer**: `podcast-report reset` does not lift the in-process pause, and nothing is `in_progress` during a pause, so the restart costs no failure. If recording the deferral itself fails, the failure is counted normally and no quota alert is sent (the give-up alert still fires eventually). **Accepted risk:** a quota error that is somehow specific to one episode would defer it forever and, being the oldest due row, block newer episodes behind it; nothing realistic triggers that today (a 600 s piece is ~19k tokens), and the repeating alert keeps it visible. The same Gemini account also feeds the Rundown/FP editors, Semafor routing and Gemini TTS. The daily jobs do **not** defer like this: their editors now fail the job on a Gemini error, and `pipeline/gemini_quota.py` alerts at most once per 6 h (see "Gemini account quota and the daily jobs"); Semafor routing leaves files pending (see "Content Routing"); Gemini TTS has its own OpenAI fallback.

**Alerts** (Telegram General via `alerts.send_alert`, always through `alerts.send_alert_bounded`; see "Alert worker" below): give-up (retry budget spent, including via restart recovery); Gemini account quota/billing (HTTP 402 `error`, 429 `warning`, from the child; one per delivered streak, re-alerted at most every 6 h, rows deferred rather than failed, see above); discovery failed 4 consecutive ticks (fetch/parse error or a feed parsing to zero items; one alert per streak, re-armed by a success); `r2_key` collision at discovery (once per process; a restart re-alerts once); duration headroom (`info`, see below); and `could not record failure ... row stuck in_progress` when the database refuses the failure itself (the row is re-queued by the next consumer start).

**Feed fetch bounds.** `fetch_feed_xml` bounds the whole exchange, not only the body: the consumer is single-threaded and a stalled discovery would stall every feed.
- **Manual redirects.** The client uses `follow_redirects=False`. Up to `FEED_MAX_REDIRECTS` (5) hops are followed by hand; `Location` is resolved against the current URL (relative works), only `http`/`https` targets are accepted, a redirect with no `Location` or a sixth redirect is a `FeedFetchError`. A redirect response is closed and its body is **never read** (httpx would otherwise consume an attacker-sized redirect body inside `send`). Only the final response body is read, through the **10 MB cap** and deadline loop.
- **One deadline** (`FEED_FETCH_DEADLINE_S` = 60 s) spans every hop and is checked between hops and chunks; the 30 s httpx timeout still applies underneath, but it is **per phase** (connect, write, read, pool), not per read or total. httpx does not cover DNS resolution at all; the thread join below is what bounds the caller in that case.
- **Abandonable worker thread.** The whole fetch runs on a daemon thread that the caller joins for the total deadline, which also covers connect and header waits that no in-loop check can see. On timeout the thread is abandoned (a GET has no side effects; it stops itself if it ever wakes) and `FeedFetchError` is raised. An abandoned thread usually exits within about one httpx phase (30 s) of the join, but that is **not a bound**: a stuck DNS lookup, trickling headers, or blocked cleanup can keep it alive indefinitely. While it lives, every discovery tick fails with `previous feed fetch still running` (each counts as a failed tick, so the 4-tick health alert still fires). **Recovery:** if that error persists across ticks, restart the consumer — between episode runs if you can (`podcast-report list` shows no `in_progress`), since interrupting a running job costs it a failure. **Single-flight:** a module-level slot is claimed under a lock *before* the thread starts and keeps holding it while it is alive (running or abandoned), and a new fetch fails at once with `FeedFetchError("previous feed fetch still running")`, so two concurrent callers cannot both start a thread and at most one ever leaks. Worker exceptions reach the caller with their original type. No `FeedFetchError` message names the (possibly signed) URL, but an `httpx.HTTPStatusError` propagated from the worker does carry it, so every caller that stores or alerts on a fetch error scrubs it with `podcast_child.scrub_detail`.

**Alert worker.** `alerts.send_alert_bounded` enqueues the alert on a bounded queue (8) served by **one** lazily started module-level daemon worker (restarted only if it died, never a second beside a live one; same shape as `tts/render.py`'s alert worker) and waits on the job for at most 15 s. It returns `True`/`False` (the sender's answer; `False` also if it raised, with the text logged), `"timeout"` (not finished in time: **delivery unknown**, it may still go out late, and a hung send holds the worker so later alerts queue behind it) or `"dropped"` (queue full: the text is logged at ERROR and never sent). A hung pigeon therefore leaks at most one thread, and never stalls the consumer for more than 15 s per alert. Callers log the value as `alert result=...`.

**Duration delta.** The check is asymmetric (`podcast_transcribe._check_duration`; one helper, `duration_allowance(decoded_s, rss_duration_s)`, also feeds the executor's stats so they cannot drift). Decoded audio **shorter** than the RSS duration by more than `max(120 s, 8% of RSS)` (`DURATION_SHORTFALL_MIN_S`/`_FRACTION`) is refused as likely truncated or the wrong file: this is the truncation check and is unchanged. Decoded audio **longer** (or equal) by more than `max(600 s, 20% of RSS)` (`DURATION_EXCESS_MIN_S`/`_FRACTION`) is refused as more inserted audio than expected. The error names the side: `decoded 4000s vs RSS 3000s (+1000s; allowed +600s/-240s)`. **Why the long side is loose:** the host inserts ads dynamically (CDN URL says `media_type=dynamic`) and that only ever *adds* audio. Observed decoded-minus-RSS: +141, +161, +160, +171, +250, +255 s; the Oct 1 episode (61 min) used 86% of its 296 s allowance under the old symmetric rule, and a shorter episode with ~4 minutes of ads would have been refused. A too-long file is not a truncation, wrong-file detection by duration was never strong, and the cost of extra audio is only extra ~10-minute pieces inside the one 1800 s child deadline. **The 600 s / 20% numbers are an operational margin, not a calibrated boundary**: six observations justify loosening, not this exact value. The long side is an availability-oriented sanity check, not recording-identity verification: it accepts, e.g., a complete but wrong 30-minute file against a 20-minute RSS duration (the downloader checks completeness and a size ceiling only), and the headroom alert fires only after publication. Reassess against `stats_json` deltas and `child_elapsed_s` as episodes accumulate. Neither bound is in `transcription_policy_digest`, so changing them never invalidates checkpoints; both reuse paths (a cached whole transcript, and checkpoint reuse in `transcribe_episode`) re-run `_check_duration` with the current rules. On completion `stats_json` records `decoded_duration_s`, `rss_duration_s`, `decoded_minus_rss_s`, `allowed_s` (the allowance for the side the gap is on, so `abs(diff) / allowed_s` is the headroom fraction), `allowed_short_s`, `allowed_long_s`, `pieces`, `input_tokens`, `output_tokens`, `asr_skipped_s` (seconds of untranscribed edge ads, 0 normally), `child_elapsed_s` and `publish` (`published`/`reconciled`); past 75% of that allowance an `info` alert fires, saying whether the audio is longer or shorter than the RSS duration. That is the early warning before refusals begin; refusals start at 100%. Rows completed before 2026-10-20 have only `allowed_s`, computed under the old symmetric formula.

**Operator cautions.**
- **A running job blocks the single-threaded consumer** for up to ~30 minutes (the child deadline, which now includes the TTS render) plus an upload and a feed regeneration. Email ingest, The Rundown and FP Digest wait; they are not lost. A queue-pull failure (`Queue pull failed`) `continue`s the loop before `_podcast_tick`, so podcast work is skipped for that iteration.
- **Cost:** about $0.20-0.40 per episode for Gemini ASR, plus TTS.
- **`dry-run` never prints the signed enclosure URL**: its progress line names `<source>/<guid>`, and its error text goes through `scrub_detail`.
- **Never run the executor by hand**; `enqueue` only admits. Same single-executor rule as "Daily Job Execution Model".

**Accepted gaps.**
- **Parent-side R2 upload and feed regeneration have no whole-operation deadline.** Both are shared with every feed's publisher and have SDK socket timeouts only, which a trickling or half-open R2 exchange can outlast. A hung exchange stalls the single-threaded consumer with the podcast job `in_progress` (a consumer restart re-queues it and counts as a failure). This is deliberately **not** moved onto an abandonable thread: an abandoned feed PUT that wakes late could overwrite a newer snapshot of the feed, which is worse than a visible stall.
- If Slow Boring resumes cross-posting transcripts, both paths fire and the feed gets two "Report:" items for one episode.
- Sponsor reads are marked by the transcriber and skipped by the writer; a missed ad read can leak a sentence into a script.
- Episode `<pubDate>` is publish time (what `publish_script` does for every feed); the title carries the original date. Backfills therefore appear as new items.
- Re-publishing is unsupported: `reset` refuses a `completed` row. A row that is `pending`/`errored` although its episode is already live (completion could not be recorded) reconciles on the next run and keeps the existing audio; it never re-renders.
- Raw transcripts never leave the host: only the AI briefing is published, with show notes saying it is an unofficial briefing and linking the original episode.

## Landing the Plane (Session Completion)

**When ending a work session**, you MUST complete ALL steps below. Work is NOT complete until `git push` succeeds.

**MANDATORY WORKFLOW:**

1. **File issues for remaining work** - Create issues for anything that needs follow-up
2. **Run quality gates** (if code changed) - Tests, linters, builds
3. **Update issue status** - Close finished work, update in-progress items
4. **PUSH TO REMOTE** - This is MANDATORY:
   ```bash
   git pull --rebase
   bd dolt push   # sync bead DB to DoltHub (git-free; beads is NOT in git)
   git push
   git status  # MUST show "up to date with origin"
   ```
5. **Clean up** - Clear stashes, prune remote branches
6. **Verify** - All changes committed AND pushed
7. **Hand off** - Provide context for next session

**CRITICAL RULES:**
- Work is NOT complete until `git push` succeeds
- NEVER stop before pushing - that leaves work stranded locally
- NEVER say "ready to push when you are" - YOU must push
- If push fails, resolve and retry until it succeeds

<!-- BEGIN BEADS INTEGRATION v:1 profile:minimal hash:7510c1e2 -->
## Beads Issue Tracker

This project uses **bd (beads)** for issue tracking. Run `bd prime` to see full workflow context and commands.

### Quick Reference

```bash
bd ready              # Find available work
bd show <id>          # View issue details
bd update <id> --claim  # Claim work
bd close <id>         # Complete work
```

### Rules

- Use `bd` for ALL task tracking — do NOT use TodoWrite, TaskCreate, or markdown TODO lists
- Run `bd prime` for detailed command reference and session close protocol
- Use `bd remember` for persistent knowledge — do NOT use MEMORY.md files

**Architecture in one line:** issues live in a local Dolt DB; sync uses `refs/dolt/data` on your git remote; `.beads/issues.jsonl` is a passive export. See https://github.com/gastownhall/beads/blob/main/docs/SYNC_CONCEPTS.md for details and anti-patterns.

## Session Completion

**When ending a work session**, you MUST complete ALL steps below. Work is NOT complete until `git push` succeeds.

**MANDATORY WORKFLOW:**

1. **File issues for remaining work** - Create issues for anything that needs follow-up
2. **Run quality gates** (if code changed) - Tests, linters, builds
3. **Update issue status** - Close finished work, update in-progress items
4. **PUSH TO REMOTE** - This is MANDATORY:
   ```bash
   git pull --rebase
   git push
   git status  # MUST show "up to date with origin"
   ```
5. **Clean up** - Clear stashes, prune remote branches
6. **Verify** - All changes committed AND pushed
7. **Hand off** - Provide context for next session

**CRITICAL RULES:**
- Work is NOT complete until `git push` succeeds
- NEVER stop before pushing - that leaves work stranded locally
- NEVER say "ready to push when you are" - YOU must push
- If push fails, resolve and retry until it succeeds
<!-- END BEADS INTEGRATION -->
