from __future__ import annotations

import re
from typing import TYPE_CHECKING


if TYPE_CHECKING:
    from pathlib import Path

import pytest

from email_processor.api import EmailProcessor, NoHtmlContentFoundError


# ------------------------------------------------------------------------------
# Sample Emails for Testing
# ------------------------------------------------------------------------------

# A well-formed multipart email with both plain text and HTML parts.
MULTIPART_EMAIL = """\
Delivered-To: test@example.com
Date: Mon, 27 Jan 2025 19:32:33 +0000
Subject: Test Email
Content-Type: multipart/alternative; boundary="BOUNDARY"
MIME-Version: 1.0

--BOUNDARY
Content-Type: text/plain; charset="UTF-8"

This is plain text.

--BOUNDARY
Content-Type: text/html; charset="UTF-8"

<html>
  <head><title>Test Email</title></head>
  <body>
    <p>This is the <strong>HTML</strong> content.</p>
  </body>
</html>
--BOUNDARY--
"""

# A single-part email that only contains an HTML part.
SINGLEPART_EMAIL = """\
Date: Tue, 28 Jan 2025 10:00:00 +0000
Subject: SinglePart Test
Content-Type: text/html; charset="UTF-8"
MIME-Version: 1.0

<html>
  <head></head>
  <body>
    <p>Single part email content.</p>
  </body>
</html>
"""

# An email which does not contain any HTML part.
NO_HTML_EMAIL = """\
Content-Type: text/plain; charset="UTF-8"
MIME-Version: 1.0

Just plain text, no HTML here.
"""

# An email that exercises the HTML cleaning logic.
# It includes hidden content, artificial line breaks, a blockquote, and paragraphs.
CLEANING_EMAIL = """\
Date: Wed, 29 Jan 2025 12:00:00 +0000
Subject: Cleaning Test!
Content-Type: text/html; charset="UTF-8"
MIME-Version: 1.0

<html>
  <body>
    <div style="display: none;">Hidden preview text</div>
    <p>First paragraph with an artificial line break=
    \ncontinued on the same paragraph.</p>
    <blockquote>
      <p>Quote Line 1.</p>
      <p>Quote Line 2.</p>
    </blockquote>
    <p>Second paragraph.</p>
  </body>
</html>
"""

# An email with an invalid Date header and a subject with punctuation.
INVALID_DATE_EMAIL = """\
Date: Not a real date
Subject: My apocalypse: the end is near!
Content-Type: text/html; charset="UTF-8"
MIME-Version: 1.0

<html>
  <head></head>
  <body>
    <p>Some content here.</p>
  </body>
</html>
"""


def test_parse_email_returns_correct_keys() -> None:
    """Test that parsing a well-formed email returns the expected keys."""
    processor = EmailProcessor(MULTIPART_EMAIL)
    result = processor.parse()

    # Check that all required keys are present.
    assert "date" in result
    assert "subject" in result
    assert "body" in result

    # Verify that the cleaned body includes HTML text
    assert "HTML content" in result["body"]
    # Check the date formatting (YYYY-MM-DD)
    assert re.match(r"\d{4}-\d{2}-\d{2}", result["date"])
    # Check that the subject slug does not contain punctuation
    assert ":" not in result["subject"]
    assert " " not in result["subject"]


def test_parse_email_single_part() -> None:
    """Test that single-part HTML emails are processed correctly."""
    processor = EmailProcessor(SINGLEPART_EMAIL)
    result = processor.parse()
    assert "Single part email content." in result["body"]


def test_parse_email_from_bytes_multipart() -> None:
    """Test that multipart emails can be parsed directly from bytes."""
    processor = EmailProcessor(MULTIPART_EMAIL.encode("utf-8"))
    result = processor.parse()
    assert "HTML content" in result["body"]


def test_parse_email_from_bytes_single_part() -> None:
    """Test that single-part HTML emails can be parsed directly from bytes."""
    processor = EmailProcessor(SINGLEPART_EMAIL.encode("utf-8"))
    result = processor.parse()
    assert "Single part email content." in result["body"]


def test_no_html_email_raises_error() -> None:
    """Test that an email without any HTML part raises NoHtmlContentFoundError."""
    processor = EmailProcessor(NO_HTML_EMAIL)
    with pytest.raises(NoHtmlContentFoundError):
        processor.parse()


def test_hidden_content_removed() -> None:
    """
    Test that HTML elements with style 'display: none' are removed from the
    output.
    """
    processor = EmailProcessor(CLEANING_EMAIL)
    result = processor.parse()
    # The hidden text should not appear in the cleaned body.
    assert "Hidden preview text" not in result["body"]


@pytest.mark.parametrize(
    "style",
    [
        # Bloomberg's Money Stuff preheader since 2026-10-26: no space.
        "display:none;max-height:0;overflow:hidden",
        "display:none!important;line-height:0px!important;",
        "DISPLAY : NONE",
        "color:red; display:\tnone",
    ],
)
def test_hidden_content_removed_regardless_of_spacing(style: str) -> None:
    """``display:none`` hides an element however it is spaced. The preheader
    it hides (a subtitle padded with hundreds of zero-width non-joiners) used
    to leak into the TTS text and make Gemini skip the opening of the episode.
    """
    padding = "\u200c " * 250
    email_text = (
        "Date: Wed, 29 Jan 2025 12:00:00 +0000\n"
        "Subject: Money Stuff: Hidden Test\n"
        'Content-Type: text/html; charset="UTF-8"\n'
        "MIME-Version: 1.0\n\n"
        f'<html><body><div style="{style}">BDCs, day trading. {padding}</div>'
        "<p>Visible paragraph.</p></body></html>\n"
    )
    body = EmailProcessor(email_text).parse()["body"]
    assert "BDCs" not in body
    assert "\u200c" not in body
    assert body == "Visible paragraph."


def test_display_property_lookalikes_are_kept() -> None:
    """Only ``display`` itself hides; ``mso-display:none`` or a value like
    ``none-ish`` does not match a broader pattern by accident."""
    email_text = (
        "Date: Wed, 29 Jan 2025 12:00:00 +0000\n"
        "Subject: Lookalike\n"
        'Content-Type: text/html; charset="UTF-8"\n'
        "MIME-Version: 1.0\n\n"
        '<html><body><div style="mso-display:none">Kept one.</div>'
        '<p style="display:block">Kept two.</p></body></html>\n'
    )
    body = EmailProcessor(email_text).parse()["body"]
    assert "Kept one." in body
    assert "Kept two." in body


def test_artificial_line_break_removal() -> None:
    """
    Test that artificial line breaks (e.g. '= \n') are removed.
    In our sample, note that the artificial break appears as "= "
    followed by a newline in the raw HTML.
    """
    processor = EmailProcessor(CLEANING_EMAIL)
    result = processor.parse()
    # There should be no "=\n" patterns in the cleaned output.
    assert "= " not in result["body"]
    assert "continued on the same paragraph." in result["body"]


def test_blockquote_markers() -> None:
    """
    Test that <blockquote> sections in the HTML are annotated with markers
    indicating the beginning and end of a blockquote.
    """
    processor = EmailProcessor(CLEANING_EMAIL)
    result = processor.parse()
    cleaned = result["body"]
    assert "Block quote begins." in cleaned
    assert "Block quote ends." in cleaned
    # Make sure that the original quoted text is preserved.
    assert "Quote Line 1." in cleaned
    assert "Quote Line 2." in cleaned


def test_paragraph_separation() -> None:
    """
    Test that <p> tags yield extra newlines so that paragraphs remain
    clearly separated.
    """
    processor = EmailProcessor(CLEANING_EMAIL)
    result = processor.parse()
    cleaned = result["body"]
    # Check that there are at least two consecutive newlines before "Second paragraph."
    assert "\n\nSecond paragraph." in cleaned


def test_invalid_date_and_subject_slugification() -> None:
    """
    Test that if the Date header is missing or invalid, a default date is used,
    and that the subject is slugified (i.e. punctuation removed and spaces
    replaced with dashes).
    """
    processor = EmailProcessor(INVALID_DATE_EMAIL)
    result = processor.parse()
    # As the date is invalid, we expect fallback value "9999-12-31".
    assert result["date"] == "9999-12-31"
    # The subject "My apocalypse: the end is near!" should be slugified.
    # Expected slug: "My-apocalypse-the-end-is-near"
    assert result["subject"] == "My-apocalypse-the-end-is-near"


def test_write_text_file(tmp_path: Path) -> None:
    """
    Test that write_text_file writes out the cleaned body text
    into the emails directory with the correct filename.
    """
    processor = EmailProcessor(MULTIPART_EMAIL)
    output_path = processor.write_text_file(output_dir=tmp_path)

    # The file should exist.
    assert output_path.exists()

    # The content of the file should match the cleaned text.
    file_content = output_path.read_text(encoding="utf-8")
    result = processor.parse()
    assert file_content == result["body"]

    # Test that the filename is constructed as "{date}-{subject}.txt"
    expected_filename = f"{result['date']}-{result['subject']}.txt"
    assert output_path.name == expected_filename


def test_integration_full_processing() -> None:
    """
    Integration test: Process an email from raw input through the entire pipeline
    and verify that the output dictionary meets all requirements.
    """
    raw_email = CLEANING_EMAIL
    processor = EmailProcessor(raw_email)
    result = processor.parse()

    # Check metadata extraction
    assert re.match(r"\d{4}-\d{2}-\d{2}", result["date"])
    # Check subject has been slugified
    assert result["subject"] == "Cleaning-Test"
    # Check that the body does not contain hidden content or artificial breaks,
    # but does contain markers for blockquotes and extra newlines for <p>.
    body = result["body"]

    assert "Hidden preview text" not in body
    assert "Block quote begins." in body
    assert "Block quote ends." in body
    # There should be a double newline before each paragraph (heuristic)
    assert "\n\n" in body


def test_footnotes_inlining() -> None:
    """
    Test that a footnote pointer in the main text is replaced with an inline
    version (without the original pointer) that includes the footnote text, and
    that the standalone footnote definition is removed.
    """
    raw_email = """\
Date: Thu, 30 Jan 2025 15:00:00 +0000
Subject: Footnote Test
Content-Type: text/html; charset="UTF-8"
MIME-Version: 1.0

<html>
  <body>
    <p>This is main text with a footnote pointer [1] in it.</p>
    <p>Some additional text [2] in the body.</p>
    <hr>
    <p>[1] This is the first footnote content that should be inlined.</p>
    <p>[2] Second footnote, inlining as well.</p>
  </body>
</html>
"""
    processor = EmailProcessor(raw_email)
    result = processor.parse()
    body = result["body"]

    # The pointers should be replaced with the inlined footnotes, without the
    # original pointer strings.
    assert (
        "Footnote begins. This is the first footnote content that should be inlined."
        " Footnote ends." in body
    )
    assert "Footnote begins. Second footnote, inlining as well. Footnote ends." in body
    # Confirm that the original pointers [1] and [2] do not remain.
    assert "[1]" not in body
    assert "[2]" not in body


def test_missing_footnote_degrades_instead_of_raising() -> None:
    """
    A pointer with no matching footnote definition must not fail the parse: the
    surrounding text is kept and only the unmatched pointer is dropped, while a
    pointer that does have a definition is still inlined.

    Raising here used to fail the whole email, and on the email path a failed
    parse is never acked, so the message was redelivered forever
    (my-podcasts-ad4.17).
    """
    raw_email = """\
Date: Fri, 31 Jan 2025 12:00:00 +0000
Subject: Missing Footnote Test
Content-Type: text/html; charset="UTF-8"
MIME-Version: 1.0

<html>
  <body>
    <p>Main text with an undefined footnote pointer [3]. And a real one [1].</p>
    <hr>
    <p>[1] This footnote is defined, but pointer [3] is not.</p>
  </body>
</html>
"""
    body = EmailProcessor(raw_email).parse()["body"]
    assert "Main text with an undefined footnote pointer. And a real one" in body
    # The space before a matched pointer is kept, byte for byte.
    assert (
        "And a real one Footnote begins. This footnote is defined, but pointer"
        " [3] is not. Footnote ends.." in body
    )


# Minimal fixture from the real ACX email that raised 'Footnote 107 not found.'
# ("Obscure Pregnancy Interventions", 2022-04-07): a block quote from UpToDate
# whose bracketed numbers are linked citations, not footnotes. The post has no
# footnote definitions at all.
ACX_CITATION_EMAIL = """\
Date: Thu, 07 Apr 2022 12:00:00 +0000
Subject: Obscure Pregnancy Interventions
Content-Type: text/html; charset="UTF-8"
MIME-Version: 1.0

<html>
  <body>
    <p>Here is the relevant part (according to UpToDate):</p>
    <blockquote><p>A small but statistically significant association between
    advancing paternal age and risk of autism spectrum disorder (ASD) has also
    been observed [<a href="https://email.mg1.substack.com/c/x">101-106</a>].
    As an example, a dose-response meta-analysis of 27 observational studies
    reported that a 10-year increase in paternal age resulted in a 21 percent
    increased risk of autism in the child [<a
    href="https://email.mg1.substack.com/c/y">107</a>]. A study of over
    14,000 Dutch patients reported that males over age 40 were 3.3 times as
    likely to have a child affected with ASD [<a
    href="https://email.mg1.substack.com/c/z">108</a>].</p></blockquote>
    <p>So the risk is real but small.</p>
  </body>
</html>
"""


def test_unmatched_citation_brackets_do_not_fail_parse(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level("WARNING", logger="email_processor.api"):
        body = EmailProcessor(ACX_CITATION_EMAIL).parse()["body"]
    warnings = [r.getMessage() for r in caplog.records]
    assert warnings == [
        "Dropped 2 footnote pointer(s) with no matching footnote: [107], [108]"
    ]
    # Ranges and lists were never treated as pointers and are left alone.
    assert "[101-106]" in body
    assert "increased risk of autism in the child. A study of over" in body
    assert "affected with ASD." in body
    assert "So the risk is real but small." in body
    assert "[107]" not in body
    assert "[108]" not in body
    assert "Footnote begins." not in body


def test_remove_text_after_last_footnote_div() -> None:
    """
    Verify that text appearing after the final footnote-(digit) DIV
    is removed. In this example, there are two footnote DIVs, then
    additional text. That extra text should not appear in the final
    output at all.
    """
    raw_email = """\
Date: Sat, 01 Feb 2025 10:00:00 +0000
Subject: Footnotes Div Test
Content-Type: text/html; charset="UTF-8"
MIME-Version: 1.0

<html>
<body>
  <div class="article">
    <p>This is the main article content.</p>
    <p>This is main text with a footnote pointer [1] in it.</p>
    <p>Some additional text [2] in the body.</p>
    <div id="footnote-1" style="font-style: italic;">
      <p>[1] This is the first footnote content that should be inlined.</p>
    </div>
    <div id="footnote-2" style="font-style: italic;">
      <p>[2] Second footnote, inlining as well.</p>
    </div>
  </div>
  <div class="post-article-content">
    <h2>Related Articles</h2>
    <ul>
      <li><a href="#">Article 1</a></li>
      <li><a href="#">Article 2</a></li>
    </ul>
    <p>This is some extra text after the footnotes that should be removed.</p>
  </div>
</body>
</html>
"""
    processor = EmailProcessor(raw_email)
    result = processor.parse()
    body = result["body"]

    # Main article content should remain.
    assert "This is the main article content." in body

    # The pointers should be replaced with the inlined footnotes, without the
    # original pointer strings.
    assert (
        "Footnote begins. This is the first footnote content that should be inlined."
        " Footnote ends." in body
    )
    assert "Footnote begins. Second footnote, inlining as well. Footnote ends." in body

    # All following content should be removed.
    assert "Related Articles" not in body
    assert "Article 1" not in body
    assert "Article 2" not in body
    assert (
        "This is some extra text after the footnotes that should be removed" not in body
    )


def test_footnote_div_children_preserved() -> None:
    """
    Test that children of the last footnote div are preserved when removing
    content after it. This test specifically addresses the bug where using
    find_all_next() would incorrectly include and remove children of the
    last footnote div.
    """
    raw_email = """\
Date: Sun, 02 Feb 2025 14:00:00 +0000
Subject: Footnote Children Test
Content-Type: text/html; charset="UTF-8"
MIME-Version: 1.0

<html>
<body>
  <div class="article">
    <p>This is the main article content with a footnote [4].</p>
    <div id="footnote-4" style="font-style: italic;">
      <p style="margin: 16px 0;">[4] It's net investment income, so they can <a href="https://example.com/link" style="color: #000000;">deduct investment expenses</a>, but not operating expenses.</p>  # noqa: E501
    </div>
  </div>
  <div class="footer">
    <p>This footer content should be removed.</p>
  </div>
</body>
</html>
"""
    processor = EmailProcessor(raw_email)
    result = processor.parse()
    body = result["body"]

    # Main article content should remain.
    assert "This is the main article content" in body

    # The footnote should be inlined with its link text preserved.
    # The link text "deduct investment expenses" should appear in the inlined footnote.
    assert "deduct investment expenses" in body
    assert "but not operating expenses" in body

    # The footnote should be properly inlined.
    assert "Footnote begins." in body
    assert "Footnote ends." in body

    # Footer content after the footnote div should be removed.
    assert "This footer content should be removed" not in body


# --- Heading separation tests (Bloomberg/Levine section headers) ---

# Minimal reproduction: paragraphs directly followed by h2 headings.
# The bare <h2> case (no table wrapper) clearly demonstrates the bug where
# heading text gets glued to the end of the previous paragraph.
HEADING_AFTER_PARAGRAPH_EMAIL = """\
Date: Wed, 26 Feb 2026 19:00:00 +0000
Subject: Money Stuff: Test Headings
Content-Type: text/html; charset="UTF-8"
MIME-Version: 1.0

<html>
<body>
  <p>Sometimes they give you the satisfaction of being right.</p>
  <h2>Optimum</h2>
  <p>We have talked a few times about this topic.</p>
  <h2>Venture fraud</h2>
  <p>One model you could have is interesting.</p>
</body>
</html>
"""


def test_heading_separated_from_preceding_paragraph() -> None:
    """
    Section headings (h1-h6) must be separated from the preceding paragraph
    by a blank line, not glued to the end of the previous text.

    Reproduces a long-standing bug in Levine email processing where e.g.
    "...satisfaction of being right. Optimum" appeared on one line.
    """
    processor = EmailProcessor(HEADING_AFTER_PARAGRAPH_EMAIL)
    result = processor.parse()
    body = result["body"]

    # Each heading must NOT be glued to the end of the previous paragraph.
    # Bad:  "...being right. Optimum"
    # Good: "...being right.\n\nOptimum"
    assert "right.\n\nOptimum" in body, (
        f"Heading 'Optimum' not separated from preceding paragraph.\n"
        f"Got: ...{body[body.find('right') - 5 : body.find('Optimum') + 15]!r}"
    )

    assert "topic.\n\nVenture fraud" in body, (
        f"Heading 'Venture fraud' not separated from preceding paragraph.\n"
        f"Got: ...{body[body.find('topic') - 5 : body.find('Venture') + 20]!r}"
    )


def test_heading_separated_from_following_paragraph() -> None:
    """
    Section headings should also have a blank line before the next paragraph.
    """
    processor = EmailProcessor(HEADING_AFTER_PARAGRAPH_EMAIL)
    result = processor.parse()
    body = result["body"]

    assert "Optimum\n\nWe have" in body
    assert "Venture fraud\n\nOne model" in body
