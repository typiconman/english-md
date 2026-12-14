"""Tests for the OCR-to-Markdown drafting (no Tesseract needed)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extract_text as x  # noqa: E402


def line(text, x0=200, y=500, side=0):
    return dict(side=side, x=x0, right=x0 + 900, y=y, text=text, conf=95.0)


def draft(lines, offset=-269):
    rubrics = [x.re.compile(r, x.re.I) for r in x.RUBRICS]
    return [x.to_markdown(b) for b in x.make_blocks([(2, 2550, lines)], rubrics, offset, {"thereof"})]


def test_parse_pages():
    assert x.parse_pages("2-4,7") == [2, 3, 4, 7]


def test_hyphenation():
    assert x.join("there-", "of it", {"thereof"}) == "thereof it"
    assert x.join("the Ever-", "virgin", set()) == "the Ever-virgin"


def test_headings_rubrics_paragraphs_and_page_tags():
    out = draft([line("TONE I"), line("On Sunday evening", 500),
                 line("Rejoice, O Theotokos, and the fruit there-", 280),
                 line("of. Glory to thee!"), line("Glory...: 0 Virgin, pray.", 280)])
    assert out[0] == "## Tone I"
    assert out[1] == x.CENTER + "\n\n<<271>>*On Sunday evening*"
    assert out[2] == "Rejoice, O Theotokos, and the fruit thereof. Glory to thee!"
    assert out[3] == "*Glory…:* O Virgin, pray."


def test_split_justified_line_is_rejoined():
    def word(text, left, block):
        return dict(text=text, left=left, top=500, width=100, height=40, conf="90",
                    block_num=block, par_num=1, line_num=1)
    lines = x.page_lines([word("Lord!", 400, 2), word("Rejoice,", 900, 1)], 2550, 1, 195, 2940)
    assert [ln["text"] for ln in lines] == ["Lord! Rejoice,"]
