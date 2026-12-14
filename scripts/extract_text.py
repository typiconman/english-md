#!/usr/bin/env python3
"""OCR a scanned book and draft its Markdown chapters.

Two steps, both run on a book folder (e.g. ``MenaionLambertsenAppendices/``)::

    python scripts/extract_text.py ocr   BOOK --pdf scan.pdf --pages 2-18
    python scripts/extract_text.py draft BOOK

``ocr`` runs Tesseract on each page and keeps the result, with the position of
every word, in ``BOOK/ocr/pNNN.tsv`` (NNN = page of the PDF).  It needs
``pdftoppm`` (poppler-utils) and ``tesseract``.

``draft`` turns those files into ``BOOK/chapters/*.md``: it reads the columns in
order, drops running heads and page footers, finds paragraphs by their
indentation, rejoins hyphenated words, adds ``<<page>>`` tags and marks tones,
odes and rubrics.  It does not overwrite existing files unless ``--force`` is
given, so proofread chapters are safe; use ``--out DIR`` to draft elsewhere and
compare.  The result is a *draft*: proofread it against the scan.

What is particular to a book goes in ``BOOK/ocr/extract.toml`` (everything is
optional; without it, all OCR'd pages become one chapter)::

    offset = -269            # as in library.toml: PDF page = printed page + offset
    columns = 2              # 1 or 2
    top = 195                # skip lines above this (running head), in pixels at 300 dpi
    bottom = 2940            # skip lines below this (folio, footer)
    rubrics = ['^Kontakion']   # more lines to set as centered italic (regular expressions)

    [page_top]               # exceptions to `top`, by PDF page
    4 = 330

    [[chapter]]
    file = "01-paraclesis"
    name = "Canon of Supplication"      # for manifest.xml
    pages = "2-3"                       # PDF pages
    head = ["# Canon of Supplication", "**Known as the Paraclysis Canon**"]   # centered
    replace = [["Judza", "Judæa"]]      # corrections applied to the draft

``draft`` also writes ``BOOK/manifest.xml`` if the book has none, taking the
title and edition from library.toml.
"""
from __future__ import annotations

import argparse
import csv
import re
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from xml.sax.saxutils import quoteattr

try:
    import tomllib  # Python 3.11+
except ImportError:  # pragma: no cover
    import tomli as tomllib  # type: ignore

DPI = 300
CENTER = "{{text_align=center}}"

DAY = r"(Sunday|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday)"
RUBRICS = [
    r"^Chanted in Tone",
    r"^(Dogmaticon|At the Aposticha|Dismissal Theotokion)\.?$",
    rf"^On {DAY} (evening|at Matins)\.?$",
    rf"^{DAY} (Vespers|Lauds|Matins)( and {DAY} (Lauds|Matins))?\.?$",
]
TONE = re.compile(r"^TONE ([IVXl1|]+)$", re.I)
ODE = re.compile(r"^(?:Ode|Ope|Ober|Opr|Opel|Ops|Obe|ObDE|OpDE)\s?([IVXl1|]+)$", re.I)  # with common misreadings
#: openings of paragraphs that are printed in italics
ITALIC_LEAD = re.compile(r"^((?:<<\d+>>)?)(Irmos:|Glory…[:;]|Now & ever…[:;]|Note:)")
#: prefixes whose hyphen belongs to the word when it falls at the end of a line
COMPOUNDS = {"all", "ever", "loving", "bridal", "middle", "life", "most", "well", "much",
             "god", "first", "many", "new", "self", "dry", "fore"}


def load_dictionary() -> set:
    try:
        text = Path("/usr/share/dict/words").read_text(encoding="utf-8")
    except OSError:
        return set()
    return {w.strip().lower() for w in text.splitlines()}


def parse_pages(spec: str) -> list:
    """``"2-4,7"`` → ``[2, 3, 4, 7]``."""
    pages = []
    for part in str(spec).split(","):
        first, _, last = part.partition("-")
        pages.extend(range(int(first), int(last or first) + 1))
    return pages


# --------------------------------------------------------------------------- #
# OCR
# --------------------------------------------------------------------------- #

def run_ocr(pdf: Path, pages: list, outdir: Path, lang: str, force: bool) -> None:
    outdir.mkdir(parents=True, exist_ok=True)
    for n in pages:
        target = outdir / f"p{n:03d}.tsv"
        if target.exists() and not force:
            print(f"page {n}: already done")
            continue
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "page"
            subprocess.run(["pdftoppm", "-r", str(DPI), "-f", str(n), "-l", str(n), "-gray", "-png",
                            "-singlefile", str(pdf), str(image)], check=True)
            subprocess.run(["tesseract", f"{image}.png", str(image), "-l", lang, "tsv"],
                           check=True, stderr=subprocess.DEVNULL)
            target.write_text(Path(f"{image}.tsv").read_text(encoding="utf-8"), encoding="utf-8")
        print(f"page {n}: done")


# --------------------------------------------------------------------------- #
# Layout: words → lines in reading order
# --------------------------------------------------------------------------- #

def read_tsv(path: Path):
    """Return ``(page_width, words)`` from a Tesseract TSV file."""
    width, words = 0, []
    with path.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            if r["level"] == "1":
                width = int(r["width"])
            elif r["level"] == "5" and r["text"] and r["text"].strip():
                for key in ("left", "top", "width", "height", "block_num", "par_num", "line_num"):
                    r[key] = int(r[key])
                words.append(r)
    return width, words


def find_gutter(words: list, width: int, top: int, bottom: int) -> int:
    """The x between the two columns that the fewest words cross."""
    body = [w for w in words if top < w["top"] < bottom]

    def crossing(x):
        return sum(w["left"] < x < w["left"] + w["width"] for w in body)

    return min(range(int(width * .45), int(width * .56), 5),
               key=lambda x: (crossing(x), abs(x - width / 2)))


def page_lines(words: list, width: int, columns: int, top: int, bottom: int) -> list:
    """The lines between ``top`` and ``bottom``, one column after the other."""
    gutter = find_gutter(words, width, top, bottom) if columns == 2 else width
    groups = {}
    for w in words:
        side = int(w["left"] + w["width"] / 2 > gutter)
        groups.setdefault((side, w["block_num"], w["par_num"], w["line_num"]), []).append(w)

    def height(ws):
        return sorted(w["top"] for w in ws)[len(ws) // 2]

    # Tesseract sometimes splits a justified line at a wide gap: rejoin by height
    merged = []
    for key, ws in sorted(groups.items(), key=lambda kv: (kv[0][0], height(kv[1]))):
        if merged and merged[-1][0] == key[0] and abs(height(ws) - height(merged[-1][1])) < 25:
            merged[-1][1].extend(ws)
        else:
            merged.append((key[0], list(ws)))

    lines = []
    for side, ws in merged:
        ws.sort(key=lambda w: w["left"])
        lines.append(dict(side=side, x=ws[0]["left"], right=ws[-1]["left"] + ws[-1]["width"],
                          y=height(ws), text=" ".join(w["text"] for w in ws),
                          conf=min(float(w["conf"]) for w in ws)))
    return [ln for ln in lines if top < ln["y"] < bottom]


# --------------------------------------------------------------------------- #
# Text: lines → paragraphs and headings
# --------------------------------------------------------------------------- #

def clean(text: str) -> str:
    """Fix misreadings that are safe to fix in any English liturgical book."""
    text = text.replace("|", "I").replace("Jrmos", "Irmos")
    text = re.sub(r"Now ?@ ?ever", "Now & ever", text)
    text = re.sub(r"(?<![\w-])0(?= [A-Za-z])", "O", text)  # zero for O
    return text.replace("...", "…").strip()


def join(first: str, second: str, dictionary: set) -> str:
    """Join two lines of a paragraph, undoing hyphenation."""
    if not first.endswith("-") or first.endswith("--"):
        return f"{first} {second}"
    head = first.split()[-1][:-1]
    tail = re.match(r"[\w’']*", second).group(0)
    if (head + tail).lower() in dictionary or head.lower() not in COMPOUNDS:
        return first[:-1] + second
    return first + second


def make_blocks(pages: list, rubrics: list, offset: int, dictionary: set) -> list:
    """``pages`` is ``[(pdf_page, page_width, lines)]``; returns ``[[kind, text]]``
    with kind ``p``, ``rubric``, ``h2`` (tone) or ``h3`` (ode)."""
    blocks, indented_before = [], None  # None: no paragraph is open
    for number, width, lines in pages:
        tag = f"<<{number - offset}>>"
        for side in (0, 1):
            column = [ln for ln in lines if ln["side"] == side]
            if not column:
                continue
            # the column's left margin, taken from its full-length lines
            starts = sorted(ln["x"] for ln in column if ln["right"] - ln["x"] > width * .27)
            starts = starts or sorted(ln["x"] for ln in column)
            margin = starts[len(starts) // 20]
            for ln in column:
                text = clean(ln["text"])
                if not re.search("[A-Za-z]", text) or (len(text) < 4 and ln["conf"] < 60):
                    continue  # specks and ornaments
                indented = ln["x"] > margin + 40
                tone, ode = TONE.match(text), ODE.match(text)
                if tone or ode:
                    kind, text = ("h2", "Tone ") if tone else ("h3", "Ode ")
                    text += (tone or ode).group(1).upper()
                elif any(r.search(text) for r in rubrics):
                    kind = "rubric"
                else:
                    kind = "p"
                if kind != "p":
                    # a page that begins with a heading: the tag goes into the text after it
                    if tag and kind == "rubric":
                        text, tag = tag + text, ""
                    blocks.append([kind, text])
                    indented_before = None
                    continue
                new = (indented_before is None
                       or re.match(r"(Irmos:|Glory|Now &|Note:)", text)
                       or (indented and (not indented_before or re.search(r'[.!?;:”"]$', blocks[-1][1]))))
                if new:
                    blocks.append(["p", tag + text])
                elif tag and blocks[-1][1].endswith("-"):
                    blocks[-1][1] = f"{join(blocks[-1][1], text, dictionary)} {tag}"  # word split across pages
                else:
                    blocks[-1][1] = join(blocks[-1][1], tag + text, dictionary)
                tag, indented_before = "", indented
    return blocks


def to_markdown(block: list) -> str:
    kind, text = block
    if kind in ("h2", "h3"):
        return f"{'##' if kind == 'h2' else '###'} {text}"
    if kind == "rubric":
        tag, rest = re.match(r"((?:<<\d+>>)?)(.*)", text).groups()
        return f"{CENTER}\n\n{tag}*{rest}*"
    if text.startswith(("Note:",)) or re.match(r"<<\d+>>Note:", text):
        tag, rest = re.match(r"((?:<<\d+>>)?)(.*)", text).groups()
        return f"{tag}*{rest}*"  # notes are printed wholly in italics
    return ITALIC_LEAD.sub(lambda m: f"{m.group(1)}*{m.group(2).replace(';', ':')}*", text)


def chapter_markdown(chapter: dict, blocks: list) -> str:
    head = [f"{CENTER}\n\n{line}" for line in chapter.get("head", [])]
    text = "\n\n".join(head + [to_markdown(b) for b in blocks]) + "\n"
    for old, new in chapter.get("replace", []):
        if old not in text:
            print(f"warning: {chapter['file']}: nothing to replace for {old!r}", file=sys.stderr)
        text = text.replace(old, new)
    return text


# --------------------------------------------------------------------------- #
# Draft
# --------------------------------------------------------------------------- #

def manifest_xml(book_id: str, chapters: list, library: Path) -> str:
    entry = {}
    if library.exists():
        entry = tomllib.loads(library.read_text(encoding="utf-8")).get("books", {}).get(book_id, {})
    meta = [("uuid", str(uuid.uuid4())), ("lang", "en"), ("title", entry.get("title", book_id)),
            ("latin", book_id), ("publisher", entry.get("edition", "")), ("year", entry.get("year", ""))]
    head = "".join(f"\t\t<meta name={quoteattr(k)} content={quoteattr(str(v))}/>\n" for k, v in meta)
    items = "".join(f"\t\t<chapter file={quoteattr(c['file'])} name={quoteattr(c.get('name', c['file']))}/>\n"
                    for c in chapters)
    return ('<?xml version="1.0" encoding="UTF-8" ?>\n<bookdata>\n'
            f"\t<head>\n{head}\t</head>\n\t<manifest>\n{items}\t</manifest>\n</bookdata>\n")


def draft(book: Path, out: Path, force: bool) -> None:
    spec_file = book / "ocr" / "extract.toml"
    spec = tomllib.loads(spec_file.read_text(encoding="utf-8")) if spec_file.exists() else {}
    available = {int(p.stem[1:]): p for p in (book / "ocr").glob("p[0-9]*.tsv")}
    if not available:
        sys.exit(f"No OCR files in {book / 'ocr'}: run the 'ocr' step first.")
    chapters = spec.get("chapter") or [{"file": "01", "name": book.resolve().name,
                                        "pages": ",".join(map(str, sorted(available)))}]
    rubrics = [re.compile(r, re.I) for r in RUBRICS + spec.get("rubrics", [])]
    page_top = {int(k): v for k, v in spec.get("page_top", {}).items()}
    dictionary = load_dictionary()

    targets = [out / "chapters" / f"{c['file']}.md" for c in chapters]
    existing = [t for t in targets if t.exists()]
    if existing and not force:
        sys.exit("These files exist; use --force to overwrite them or --out DIR to draft elsewhere:\n  "
                 + "\n  ".join(map(str, existing)))

    (out / "chapters").mkdir(parents=True, exist_ok=True)
    for chapter, target in zip(chapters, targets):
        pages = []
        for n in parse_pages(chapter["pages"]):
            if n not in available:
                sys.exit(f"Page {n} has not been OCR'd.")
            width, words = read_tsv(available[n])
            lines = page_lines(words, width, spec.get("columns", 2),
                               page_top.get(n, spec.get("top", 195)), spec.get("bottom", 2940))
            pages.append((n, width, lines))
        blocks = make_blocks(pages, rubrics, spec.get("offset", 0), dictionary)
        target.write_text(chapter_markdown(chapter, blocks), encoding="utf-8")
        print(f"wrote {target}")

    manifest = out / "manifest.xml"
    if not manifest.exists() and not (book / "manifest.xml").exists():
        library = Path(__file__).resolve().parent / "library.toml"
        manifest.write_text(manifest_xml(book.resolve().name, chapters, library), encoding="utf-8")
        print(f"wrote {manifest}")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = parser.add_subparsers(dest="step", required=True)
    p = steps.add_parser("ocr", help="OCR pages of a PDF into BOOK/ocr/")
    p.add_argument("book", type=Path)
    p.add_argument("--pdf", type=Path, required=True)
    p.add_argument("--pages", required=True, help='PDF pages, e.g. "2-18" or "1,3-5"')
    p.add_argument("--lang", default="eng")
    p.add_argument("--force", action="store_true", help="redo pages already OCR'd")
    p = steps.add_parser("draft", help="write Markdown chapters from BOOK/ocr/")
    p.add_argument("book", type=Path)
    p.add_argument("--out", type=Path, help="write to this folder instead of BOOK")
    p.add_argument("--force", action="store_true", help="overwrite existing chapters")
    args = parser.parse_args(argv)
    if args.step == "ocr":
        run_ocr(args.pdf, parse_pages(args.pages), args.book / "ocr", args.lang, args.force)
    else:
        draft(args.book, args.out or args.book, args.force)


if __name__ == "__main__":
    main()
