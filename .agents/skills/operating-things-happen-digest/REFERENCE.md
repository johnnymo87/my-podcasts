# The Rundown Writer Path Reference

Deep reference for `SKILL.md`. The root `AGENTS.md` ("The Rundown Pipeline",
"Directive→article matching") is the authority on design rationale; this file
maps the code.

## Contents
- Pipeline stages
- Key modules
- Database
- Levine article fetch tiers
- Writer details
- Legacy names still in the code

## Pipeline stages

1. **Levine link extraction** (`pipeline/processor.py:_cache_levine_links`,
   called while processing a Levine email): `things_happen_extractor.extract_things_happen`
   parses the `Things happen` section of the email HTML into
   `ThingsHappenLink(link_text, raw_url, headline_context)`, and the links are
   written to `/persist/my-podcasts/levine-cache/<date>.json`. No job is queued here.
2. **Enqueue** (systemd timer, Mon-Fri 04:30 ET, or
   `uv run python -m pipeline the-rundown [--date D]`): inserts a
   `pending_the_rundown` row and exits. The consumer is the only executor
   (root `AGENTS.md`, "Daily Job Execution Model").
3. **Collection** (`pipeline/things_happen_collector.py:collect_all_artifacts`),
   in work dir `/tmp/the-rundown-<job_id>/` (`MY_PODCASTS_WORK_DIR_BASE` overrides
   `/tmp`): reads the Levine cache, Semafor cache and Zvi cache within the
   adaptive lookback; resolves Bloomberg redirect URLs
   (`things_happen_extractor.resolve_redirect_url`, `requests.head`, original URL
   on failure); fetches each Levine article (`article_fetcher.fetch_all_articles`,
   1 s between requests), persisting the outcome to `levine_fetch.json` for
   retries; routes foreign-policy links to `/persist/my-podcasts/fp-routed-links/`.
4. **Editor** (`pipeline/things_happen_editor.py`, Gemini Flash-Lite): themes and
   story selection, written to `plan.json`; then `collection_done.json`. A Gemini
   failure raises, leaving neither, so the retry re-collects.
5. **Exa enrichment** (collector, `pipeline/exa_client.py`): for selected Levine
   stories whose fetch tier was not `live`, plus any directive the editor flagged
   `needs_exa`. Excludes the article's own domain and the paywall-bypass mirrors
   (`BYPASS_DOMAINS`). Results are appended to the stub, never substituted.
6. **Writer inputs** (`pipeline/consumer.py:_assemble_writer_inputs`): resolves
   each directive to article text (`__main__.find_rundown_article_source`, via
   `pipeline/article_resolver.py`), builds the ordered `(theme, article_texts)`
   sections and writes `writer_inputs.json`.
7. **Writer** (`pipeline/rundown_writer.py:generate_rundown_script`): one model
   call; see "Writer details". The consumer writes `script.txt`, `summary.txt` and
   optional `covered.json`.
8. **TTS + publish** (`pipeline/things_happen_processor.py`, run on a later
   consumer loop iteration): renders via `pipeline.tts.render_episode` with the
   `the-rundown` entry of `FEED_VOICES` (Gemini `gemini-3.8-flash-lite-tts`/Kore,
   verified per chunk, whole-episode fallback to OpenAI `tts-1-hd`/nova with a
   Telegram alert; see `pipeline/AGENTS.md` "TTS Renderer"), uploads
   `episodes/the-rundown/<slug>.mp3`, inserts the `episodes` row and regenerates
   the feeds.

## Key modules

| Module | Role |
|--------|------|
| `pipeline/things_happen_extractor.py` | Levine email -> links; redirect resolution |
| `pipeline/things_happen_collector.py` | Collection, Levine fetch + reuse, FP routing, Exa enrichment |
| `pipeline/article_fetcher.py` | Live fetch of one article, with its tier |
| `pipeline/things_happen_editor.py` | Gemini editor -> `plan.json` |
| `pipeline/article_resolver.py` | Directive -> article file (exact headline, then unique slug) |
| `pipeline/consumer.py` | `_assemble_writer_inputs`; runs the job, retries, alerts |
| `pipeline/rundown_writer.py` | Prompt (`build_rundown_prompt`) and script generation |
| `pipeline/report_engine.py` | `fetch_report_text` (model call) and `parse_report` (extraction, refusals) |
| `pipeline/llm_client.py` | The model call: Anthropic Messages API via the TeamClaude proxy |
| `pipeline/things_happen_processor.py` | TTS + publish (`FEED_SLUG = "the-rundown"`) |
| `pipeline/run_stats.py` | Content-acquisition funnel (`run-stats --work-dir`) |

## Database

`/persist/my-podcasts/state.sqlite3`, table `pending_the_rundown`:

```sql
CREATE TABLE IF NOT EXISTS pending_the_rundown (
    id TEXT PRIMARY KEY,
    date_str TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'pending',   -- pending | completed | errored
    process_after TEXT NOT NULL,              -- ISO 8601, UTC; next eligible run
    failure_count INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
```

Retries back off 1m, 2m, 4m, 8m, then 15m, and the row becomes `errored` after
about 12 hours; reset with the `resetting-errored-daily-jobs` skill. The
`sqlite3` CLI is not installed: query with `uv run python -c "import sqlite3; ..."`
(examples in `SKILL.md`).

## Levine article fetch tiers

`article_fetcher.fetch_article` makes one live request (15 s timeout, browser
headers) and reports a tier:

| Tier | Meaning | Content the writer gets |
|------|---------|-------------------------|
| `live` | HTTP 200 and at least 200 extracted chars | Article body |
| `paywalled` | HTTP 200 but under 200 chars | Headline only |
| `http_error` | Non-200 (`http_status` recorded); usually a 403/404 bot block | Headline only |
| `fetch_error` | Connection, timeout or DNS failure | Headline only |

`headline_only` survives only in `SOURCE_LABELS` for old artifacts. The tier
per article is in the work dir's `tiers.json` and drives the Exa trigger; on a
retry `levine_fetch.json` is reused, re-fetching only `fetch_error` and 429/5xx
`http_error` (root `AGENTS.md`, "Rundown retries reuse the Levine fetch").

## Writer details

- Prompt: `rundown_writer.build_rundown_prompt(sections, date_str, context_scripts)`;
  edit it there to change tone or structure.
- Call: `report_engine.fetch_report_text` -> `llm_client.complete`, a streamed
  request to `http://127.0.0.1:3457` (`teamclaude.service`, shared with
  goose-serve; no key held here), model `claude-opus-5-5`, adaptive thinking,
  effort `medium`. Overrides: `MY_PODCASTS_LLM_URL`, `MY_PODCASTS_LLM_MODEL`,
  `MY_PODCASTS_LLM_EFFORT`.
- 900 s wall-clock deadline; transient failures before any text are retried up
  to 3 times; a reply that did not end with `end_turn` is an error.
- The raw reply is persisted atomically to `raw_writer_output.txt` before
  parsing, so a retry skips the call; a parse refusal deletes it so the retry
  regenerates.
- `report_engine.parse_report(..., min_chars=500, require_tags=True)` refuses an
  empty or short script, leaked markup, or a reply with no trustworthy
  `<script>` block.
- Tests cannot reach the proxy: the autouse `_block_real_model_calls` guard in
  `pipeline/conftest.py` refuses an unpatched call and fails the test.

## Legacy names still in the code

- The `things_happen_*` module names and `process_things_happen_job` predate the
  rename to The Rundown; they are the live code.
- `pending_things_happen` (in `pipeline/db.py`) belongs to the retired per-email
  design. Nothing in production writes or reads it; only
  `test_things_happen_processor.py` uses it. Daily jobs live in
  `pending_the_rundown`.
- `_cleanup_old_work_dirs` still sweeps old `things-happen-*` work dirs.
- The retired agent design (an OpenCode agent session per job, an xAI/Grok
  client, an `opencode_session_id` column) is gone from the code; its modules
  survive only in historical `docs/plans/`.
