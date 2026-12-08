from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest

from pipeline.things_happen_processor import process_things_happen_job
from pipeline.tts import GeminiConfig, OpenAIConfig, RenderConfig


# Processors reject scripts too short to be a real episode
# (rundown_writer._MIN_SCRIPT_CHARS). A 20-char 'episode' is not a
# realistic fixture -- the 2026-08-18 incident shipped a 3-char script
# precisely because nothing downstream checked plausibility.
_FILLER = " The briefing continues with further detail." * 15


def test_process_things_happen_job_end_to_end(
    tmp_path, monkeypatch, fake_tts_render
) -> None:
    """Verify the full orchestration: resolve links, fetch, summarize, TTS, upload."""
    from pipeline.db import StateStore

    store = StateStore(tmp_path / "test.sqlite3")
    r2_client = MagicMock()

    links = [
        {
            "link_text": "Blue Owl's battles",
            "raw_url": "https://links.message.bloomberg.com/s/c/FAKE1",
            "headline_context": "How Blue Owl's battles sparked a chill",
        },
    ]

    past = (datetime.now(tz=UTC) - timedelta(hours=1)).isoformat()
    store._conn.execute(
        """INSERT INTO pending_things_happen
           (id, email_r2_key, date_str, links_json, process_after, status)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (
            "job-1",
            "inbox/raw/abc.eml",
            "2026-02-26",
            json.dumps(links),
            past,
            "pending",
        ),
    )
    store._conn.commit()

    # Mock redirect resolution
    monkeypatch.setattr(
        "requests.head",
        lambda url, **kw: type(
            "R", (), {"url": "https://bloomberg.com/article", "status_code": 200}
        )(),
    )

    # Mock article fetching (skip network)
    from pipeline.article_fetcher import FetchedArticle

    monkeypatch.setattr(
        "pipeline.things_happen_processor.fetch_all_articles",
        lambda links, **kw: [
            FetchedArticle(
                url="https://bloomberg.com/article",
                content="Full article text.",
                source_tier="archive",
            ),
        ],
    )

    # Mock the model call (LLM)
    monkeypatch.setattr(
        "pipeline.things_happen_processor.generate_briefing_script",
        lambda articles, date_str: "Here is the briefing script for today." + _FILLER,
    )

    # Mock ffprobe subprocess (rendering is stubbed by fake_tts_render)
    def fake_subprocess_run(cmd, **kwargs):
        if cmd[0] == "ffprobe":
            return subprocess.CompletedProcess(cmd, 0, stdout="60.0\n")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake_subprocess_run)

    # Mock feed regeneration (avoid R2 calls)
    monkeypatch.setattr(
        "pipeline.things_happen_processor.regenerate_and_upload_feed",
        lambda store, r2_client: None,
    )

    job = store.list_due_things_happen()[0]
    process_things_happen_job(job, store, r2_client)

    # Job should be marked completed.
    assert store.list_due_things_happen() == []

    # Episode should be inserted.
    episodes = store.list_episodes(feed_slug="the-rundown")
    assert len(episodes) == 1
    assert "The Rundown" in episodes[0].title
    assert "2026-02-26" in episodes[0].title

    # MP3 should be uploaded to R2.
    r2_client.upload_file.assert_called_once()
    upload_args = r2_client.upload_file.call_args
    # upload_file(local_path, r2_key, content_type=...)
    upload_key = upload_args[0][1]
    assert upload_key.startswith("episodes/the-rundown/")

    # Rendered with the owner's Gemini pick (T6), nova as the whole-episode
    # fallback, under the Rundown's feed identity. Hard-coded on purpose: this
    # is the production config, not whatever FEED_VOICES happens to say.
    [call] = fake_tts_render
    assert call["config"] == RenderConfig(
        primary=GeminiConfig(
            model="gemini-3.8-flash-lite-tts",
            voice="Kore",
            style="calm, measured news anchor",
        ),
        fallback=OpenAIConfig(model="tts-1-hd", voice="nova"),
    )
    assert call["feed_slug"] == "the-rundown"
    assert call["episode_id"] == "2026-02-26-the-rundown"
    assert call["text"].startswith("Here is the briefing script for today.")

    store.close()


def test_levine_email_caches_links(tmp_path) -> None:
    """Processing a Levine email with Things Happen should cache links to disk."""
    import json

    from pipeline.processor import _cache_levine_links

    levine_cache = tmp_path / "levine-cache"

    raw_html = """\
<html><body>
<h2>Things happen</h2>
<p>How <a href="https://links.message.bloomberg.com/s/c/FAKE1">Blue Owl</a> sparked a chill. <a href="https://links.message.bloomberg.com/s/c/FAKE2">Janus Bidding War</a> begins.</p>
</body></html>
"""

    _cache_levine_links(
        raw_email_html=raw_html,
        date_str="2026-02-26",
        feed_slug="levine",
        levine_cache_dir=levine_cache,
    )

    # A JSON file should be written to the cache dir.
    cache_file = levine_cache / "2026-02-26.json"
    assert cache_file.exists(), f"Expected cache file at {cache_file}"
    links = json.loads(cache_file.read_text())
    assert len(links) == 2
    assert links[0]["link_text"] == "Blue Owl"


def test_process_things_happen_job_with_script_file(
    tmp_path, monkeypatch, fake_tts_render
) -> None:
    """When script_path is provided, skip steps 1-3 and go straight to TTS."""
    import subprocess

    from pipeline.db import StateStore
    from pipeline.things_happen_processor import process_things_happen_job

    store = StateStore(tmp_path / "test.sqlite3")
    r2_client = MagicMock()

    # Insert a pending job with empty links (they won't be used).
    past = (datetime.now(tz=UTC) - timedelta(hours=1)).isoformat()
    store._conn.execute(
        """INSERT INTO pending_things_happen
           (id, email_r2_key, date_str, links_json, process_after, status)
           VALUES (?, ?, ?, ?, ?, ?)""",
        ("job-script", "inbox/raw/abc.eml", "2026-02-26", "[]", past, "pending"),
    )
    store._conn.commit()

    # Write a pre-made script to a temp file.
    script_file = tmp_path / "my_script.txt"
    script_file.write_text(
        "This is a pre-written briefing script." + _FILLER, encoding="utf-8"
    )

    # Ensure steps 1-3 are NOT called by making them raise if invoked.
    monkeypatch.setattr(
        "pipeline.things_happen_processor.resolve_redirect_url",
        lambda url: (_ for _ in ()).throw(
            AssertionError("resolve_redirect_url should not be called")
        ),
    )
    monkeypatch.setattr(
        "pipeline.things_happen_processor.fetch_all_articles",
        lambda links, **kw: (_ for _ in ()).throw(
            AssertionError("fetch_all_articles should not be called")
        ),
    )
    monkeypatch.setattr(
        "pipeline.things_happen_processor.generate_briefing_script",
        lambda articles, date_str: (_ for _ in ()).throw(
            AssertionError("generate_briefing_script should not be called")
        ),
    )

    # Mock ffprobe subprocess (rendering is stubbed by fake_tts_render).
    def fake_subprocess_run(cmd, **kwargs):
        if cmd[0] == "ffprobe":
            return subprocess.CompletedProcess(cmd, 0, stdout="45.0\n")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake_subprocess_run)

    # Mock feed regeneration.
    monkeypatch.setattr(
        "pipeline.things_happen_processor.regenerate_and_upload_feed",
        lambda store, r2_client: None,
    )

    job = store.list_due_things_happen()[0]
    process_things_happen_job(job, store, r2_client, script_path=script_file)

    # Job should be marked completed.
    assert store.list_due_things_happen() == []

    # Episode should be inserted.
    episodes = store.list_episodes(feed_slug="the-rundown")
    assert len(episodes) == 1
    assert "The Rundown" in episodes[0].title
    assert "2026-02-26" in episodes[0].title

    # R2 upload should have been called.
    r2_client.upload_file.assert_called_once()
    upload_args = r2_client.upload_file.call_args
    upload_key = upload_args[0][1]
    assert upload_key.startswith("episodes/the-rundown/")

    store.close()


def test_process_things_happen_with_show_notes(
    tmp_path, monkeypatch, fake_tts_render
) -> None:
    """When work_dir has plan.json and articles, show notes are stored."""
    from pipeline.db import StateStore
    from pipeline.things_happen_processor import process_things_happen_job

    store = StateStore(tmp_path / "test.sqlite3")
    r2_client = MagicMock()

    # Insert pending job
    past = (datetime.now(tz=UTC) - timedelta(hours=1)).isoformat()
    store._conn.execute(
        """INSERT INTO pending_things_happen
           (id, email_r2_key, date_str, links_json, process_after, status)
           VALUES (?, ?, ?, ?, ?, ?)""",
        ("job-sn", "inbox/raw/abc.eml", "2026-03-10", "[]", past, "pending"),
    )
    store._conn.commit()

    # Set up work_dir with plan.json and article files
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    plan = {
        "themes": ["Markets"],
        "directives": [
            {
                "headline": "Oil Prices Spike",
                "source": "levine",
                "priority": 1,
                "theme": "Markets",
                "needs_exa": False,
                "exa_query": "",
                "is_foreign_policy": False,
                "fp_query": "",
                "include_in_episode": True,
            }
        ],
    }
    (work_dir / "plan.json").write_text(json.dumps(plan))
    articles_dir = work_dir / "articles"
    articles_dir.mkdir()
    (articles_dir / "00-oil-prices-spike.md").write_text(
        "# Oil Prices Spike\n\nURL: https://example.com/oil\n\nText."
    )

    script_file = work_dir / "script.txt"
    script_file.write_text("The briefing script." + _FILLER, encoding="utf-8")

    # Mock subprocess and feed regen
    def fake_subprocess_run(cmd, **kwargs):
        if cmd[0] == "ffprobe":
            return subprocess.CompletedProcess(cmd, 0, stdout="60.0\n")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake_subprocess_run)
    monkeypatch.setattr(
        "pipeline.things_happen_processor.regenerate_and_upload_feed",
        lambda store, r2_client: None,
    )

    job = store.list_due_things_happen()[0]
    process_things_happen_job(
        job,
        store,
        r2_client,
        script_path=script_file,
        work_dir=work_dir,
        summary="Today's summary.",
    )

    episodes = store.list_episodes(feed_slug="the-rundown")
    assert len(episodes) == 1
    assert episodes[0].summary == "Today's summary."
    articles = json.loads(episodes[0].articles_json)
    assert len(articles) == 1
    assert articles[0]["url"] == "https://example.com/oil"

    store.close()


def test_process_things_happen_filters_by_covered_headlines(
    tmp_path, monkeypatch, fake_tts_render
) -> None:
    """When covered.json exists, show notes only include covered stories."""
    from pipeline.db import StateStore
    from pipeline.things_happen_processor import process_things_happen_job

    store = StateStore(tmp_path / "test.sqlite3")
    r2_client = MagicMock()

    # Insert pending job
    past = (datetime.now(tz=UTC) - timedelta(hours=1)).isoformat()
    store._conn.execute(
        """INSERT INTO pending_things_happen
           (id, email_r2_key, date_str, links_json, process_after, status)
           VALUES (?, ?, ?, ?, ?, ?)""",
        ("job-cov", "inbox/raw/abc.eml", "2026-03-10", "[]", past, "pending"),
    )
    store._conn.commit()

    # Set up work_dir with plan.json, articles, and covered.json
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    plan = {
        "themes": ["Markets", "Tech"],
        "directives": [
            {
                "headline": "Oil Prices Spike",
                "source": "levine",
                "priority": 1,
                "theme": "Markets",
                "needs_exa": False,
                "exa_query": "",
                "is_foreign_policy": False,
                "fp_query": "",
                "include_in_episode": True,
            },
            {
                "headline": "Banana Startup Raises Money",
                "source": "levine",
                "priority": 2,
                "theme": "Tech",
                "needs_exa": False,
                "exa_query": "",
                "is_foreign_policy": False,
                "fp_query": "",
                "include_in_episode": True,
            },
        ],
    }
    (work_dir / "plan.json").write_text(json.dumps(plan))
    articles_dir = work_dir / "articles"
    articles_dir.mkdir()
    (articles_dir / "00-oil-prices-spike.md").write_text(
        "# Oil Prices Spike\n\nURL: https://example.com/oil\n\nText."
    )
    (articles_dir / "01-banana-startup-raises-money.md").write_text(
        "# Banana Startup Raises Money\n\nURL: https://example.com/banana\n\nText."
    )

    # Writer only covered Oil, not Banana
    (work_dir / "covered.json").write_text(json.dumps(["Oil Prices Spike"]))

    script_file = work_dir / "script.txt"
    script_file.write_text("The briefing script." + _FILLER, encoding="utf-8")

    # Mock subprocess and feed regen
    def fake_subprocess_run(cmd, **kwargs):
        if cmd[0] == "ffprobe":
            return subprocess.CompletedProcess(cmd, 0, stdout="60.0\n")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake_subprocess_run)
    monkeypatch.setattr(
        "pipeline.things_happen_processor.regenerate_and_upload_feed",
        lambda store, r2_client: None,
    )

    job = store.list_due_things_happen()[0]
    process_things_happen_job(
        job,
        store,
        r2_client,
        script_path=script_file,
        work_dir=work_dir,
        summary="Today's summary.",
    )

    episodes = store.list_episodes(feed_slug="the-rundown")
    assert len(episodes) == 1
    articles = json.loads(episodes[0].articles_json)
    # Only Oil Prices Spike should appear, not Banana
    assert len(articles) == 1
    assert articles[0]["title"] == "Oil Prices Spike"
    assert articles[0]["url"] == "https://example.com/oil"

    store.close()


def test_process_the_rundown_rejects_implausibly_short_script(tmp_path, monkeypatch):
    """Mirror of the FP guard: `...` is not empty, but it is not an episode.

    The 2026-08-18 incident hit FP, but both feeds share the writer whose
    placeholder-tag bug produced the 3-char script, so both need the floor.
    """
    from pipeline.db import StateStore

    store = StateStore(tmp_path / "tr.sqlite3")
    r2_client = MagicMock()
    past = (datetime.now(tz=UTC) - timedelta(hours=1)).isoformat()
    store._conn.execute(
        """INSERT INTO pending_the_rundown
           (id, date_str, status, process_after)
           VALUES (?, ?, ?, ?)""",
        ("tr-short", "2026-03-18", "pending", past),
    )
    store._conn.commit()

    script_file = tmp_path / "short.txt"
    script_file.write_text("...", encoding="utf-8")

    def fail_if_called(cmd, **kwargs):
        raise AssertionError(f"subprocess.run should not be called: {cmd}")

    monkeypatch.setattr(subprocess, "run", fail_if_called)

    job = [j for j in store.list_due_the_rundown() if j["id"] == "tr-short"][0]
    with pytest.raises(RuntimeError, match="too short"):
        process_things_happen_job(job, store, r2_client, script_path=script_file)

    r2_client.upload_file.assert_not_called()
    store.close()
