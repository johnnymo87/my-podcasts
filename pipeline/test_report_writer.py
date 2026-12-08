from __future__ import annotations

from unittest.mock import patch

import pytest

from pipeline.report_engine import extract_script, extract_summary
from pipeline.report_writer import (
    ReportOutput,
    build_report_prompt,
    generate_report,
)


def test_interview_style_prompt_mentions_interview():
    prompt = build_report_prompt(body="B", subject="S", style="interview")
    assert "interview" in prompt.lower()
    assert "S" in prompt and "B" in prompt


def test_paper_style_prompt_mentions_paper_framing():
    prompt = build_report_prompt(body="B", subject="S", style="paper")
    low = prompt.lower()
    assert "paper" in low or "research" in low
    assert "transcript" not in low


def test_byline_included_when_present():
    prompt = build_report_prompt(
        body="B", subject="S", style="paper", byline="Jane Doe, John Roe"
    )
    assert "Jane Doe, John Roe" in prompt


def test_byline_omitted_when_empty():
    prompt = build_report_prompt(body="B", subject="S", style="paper", byline="")
    assert "Authors" not in prompt


def test_unknown_style_raises():
    with pytest.raises(ValueError):
        build_report_prompt(body="B", subject="S", style="nope")


def test_extract_script_without_tags_returns_full_text():
    assert extract_script("no tags here") == "no tags here"


def test_extract_script_with_tags_returns_inner_text():
    result = extract_script("<summary>s</summary><script>The briefing.</script>")
    assert result == "The briefing."


def test_extract_summary_absent_returns_empty():
    assert extract_summary("<script>x</script>") == ""


def test_extract_summary_with_tags_returns_inner_text():
    result = extract_summary("<summary>Two sentences.</summary><script>x</script>")
    assert result == "Two sentences."


@patch("pipeline.report_engine.complete")
def test_generate_report_extracts_and_passes_paper_style(mock_complete):
    mock_complete.return_value = (
        "<summary>Two sentence summary.</summary>"
        "<script>The full spoken script.</script>"
    )

    out = generate_report(body="body", subject="Subj", style="paper", byline="Jane Doe")

    assert isinstance(out, ReportOutput)
    assert out.script == "The full spoken script."
    assert out.summary == "Two sentence summary."
    sent = mock_complete.call_args.args[0]
    assert ("paper" in sent.lower()) or ("research" in sent.lower())
    assert "Jane Doe" in sent


@patch("pipeline.report_engine.complete")
def test_generate_report_rejects_empty_script(mock_complete):
    mock_complete.return_value = "<summary>x</summary><script>   </script>"
    with pytest.raises(RuntimeError):
        generate_report(body="b", subject="s", style="interview")


@patch("pipeline.report_engine.complete")
def test_generate_report_times_out(mock_complete):
    mock_complete.side_effect = RuntimeError("model reply exceeded its deadline")
    with pytest.raises(RuntimeError, match="deadline"):
        generate_report(body="b", subject="s")
    assert mock_complete.call_args.kwargs["timeout_s"] == 900
