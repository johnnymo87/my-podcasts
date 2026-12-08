from __future__ import annotations

from pipeline.article_fetcher import FetchedArticle
from pipeline.summarizer import build_prompt, generate_briefing_script


def test_build_prompt_includes_all_articles() -> None:
    articles = [
        FetchedArticle(
            url="https://example.com/1",
            content="Article about banks.",
            source_tier="live",
        ),
        FetchedArticle(
            url="https://example.com/2",
            content="Tech layoffs headline",
            source_tier="headline_only",
        ),
    ]
    prompt = build_prompt(articles, date_str="2026-02-26")
    assert "Article about banks" in prompt
    assert "Tech layoffs headline" in prompt
    assert "2026-02-26" in prompt
    assert "publicly available" in prompt.lower()
    assert "headline alone" in prompt.lower()


def test_generate_briefing_calls_model(monkeypatch) -> None:
    """Verify that generate_briefing_script uses the model client."""
    calls: list[tuple[str, float, str]] = []

    def _fake_complete(prompt, *, timeout_s, label):
        calls.append((prompt, timeout_s, label))
        return "  Here is your briefing script about today's news.  "

    monkeypatch.setattr("pipeline.summarizer.complete", _fake_complete)

    articles = [
        FetchedArticle(
            url="https://example.com/1", content="Test content.", source_tier="archive"
        ),
    ]
    result = generate_briefing_script(articles, date_str="2026-02-26")
    assert result == "Here is your briefing script about today's news."
    assert len(calls) == 1
    assert "Test content." in calls[0][0]
    assert calls[0][1] == 300
