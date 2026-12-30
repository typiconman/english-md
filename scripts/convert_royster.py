#!/usr/bin/env python3
"""
Convert Archbishop Dimitry (Royster)'s Priest's Service Book from the old web pages
(/data/royster/ on www.ponomar.net) to a book of this library:

    python3 scripts/convert_royster.py /path/to/public_html/data/royster
        → RoysterPriestsServiceBook/manifest.xml
          RoysterPriestsServiceBook/chapters/*.md

Existing files are kept unless --force is given, so later corrections to the Markdown are
not lost; use --out DIR to convert again elsewhere and compare.  Standard library only.

How the pages are converted:

* The tags in these pages (Netscape and FrontPage, 1997-) are badly nested, so no tree is
  built: italic, bold, color and link are followed separately, and each block of text
  becomes a list of runs with those four properties.
* red → =…=, italic → *…*, red italic (most rubrics) → =*…*=.  The two are kept apart
  because red has a meaning of its own in the Monthly Calendar.
* <p> and <br> start a new paragraph; centered lines get {{text_align=center}}; centered
  lines in bold or with an anchor become headings; rows of dashes or other signs and <hr> become ---.
* Three pages saved with FrontPage (GLUED) have lost line breaks: a centered cue such as
  "Exclamation:" stands at the end of the paragraph before it.  It is separated again.
* Links between pages are kept; web navigation (contents lists, "Back to the top") is
  dropped, because the library has its own.
* Straight quotes and spaced dots become ’ “ ” and …, as in the other books.  Wording and
  spelling are left alone except for CORRECTIONS.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import namedtuple
from html.parser import HTMLParser
from pathlib import Path
from xml.sax.saxutils import quoteattr

BOOK = "RoysterPriestsServiceBook"          # = the key in library.toml

META = [
    ("uuid", "5b0b6a5e-6d0f-4c55-9a7e-0f6f3c1d2a94"),
    ("lang", "en"),
    ("title", "Priest’s Service Book"),
    ("latin", BOOK),
    ("publisher", "Tr. by Archbishop Dimitry (Royster)"),
]

# source page, chapter file, chapter name — in the order of the printed contents, then the
# psalms and hymns that the web edition added.
CHAPTERS = [
    ("index.html", "preface", "Translator’s Note and Definitions"),
    ("Lvespers.htm", "little-vespers", "The Order of Little Vespers"),
    ("Gvespers.htm", "great-vespers", "The Order of Great Vespers"),
    ("Dvespers.htm", "daily-vespers", "The Order of Daily Vespers"),
    ("Chvesperstt.htm", "cheesefare-vespers-tue-thu", "Vespers in Cheese-Fare Week (Tuesday and Thursday)"),
    ("Chvespersmw.htm", "cheesefare-vespers-wed-fri", "Vespers in Cheese-Fare Week (Wednesday and Friday)"),
    ("CFSvespers.htm", "lenten-vespers", "Vespers on Cheese-Fare Sunday and the Other Days of the Great Fast"),
    ("GFvespers.htm", "great-friday-vespers", "Vespers on Great Friday"),
    ("Pvespers.htm", "paschal-vespers", "Paschal Vespers and Vespers on the Other Days of Bright Week"),
    ("Compline.htm", "compline", "Compline and Midnight Office"),
    ("Smatins.htm", "sunday-matins", "Matins on Sundays and Feast Days"),
    ("Dmatins.htm", "daily-matins", "The Order of Daily Matins"),
    ("Fmatins.htm", "lenten-matins", "The Order of Matins in the Great Fast"),
    ("OTmatins.htm", "matins-departed", "The Order of Matins for Those Who Have Fallen Asleep"),
    ("pmatins.htm", "paschal-matins", "Matins on the Holy and Great Sunday of Pascha"),
    ("CMOH.html", "lenten-hours", "In the Great Fast: Compline, Midnight Office and the Hours"),
    ("DailyDismissals.htm", "daily-dismissals", "The Daily Dismissals"),
    ("FestalDismissals.htm", "festal-dismissals", "The Festal Dismissals"),
    ("Megalynaria.htm", "megalynaria", "The Megalynaria for the Festivals of the Lord, the Theotokos, and the Saints"),
    ("TriodionProkeimena.htm", "prokeimena-triodion", "Prokeimena, Alleluia, Communion and Entrance Verses from the Triodion"),
    ("PentecostarianProkeimena.htm", "prokeimena-pentecostarion", "Prokeimena, Alleluia, Communion and Entrance Verses from the Pentecostarion"),
    ("SundayProkeimena.htm", "prokeimena-sunday", "The Sunday Prokeimena and Alleluia Verses in the Eight Tones"),
    ("DailyProkeimena.htm", "prokeimena-daily", "The Daily Prokeimena and Alleluia Verses"),
    ("SaintsProkeimena.htm", "prokeimena-saints", "Prokeimena, Alleluia and Communion Verses for the Common Services of the Saints"),
    ("MonthlyCalendarInfo.htm", "calendar", "The Monthly Calendar: Signs Used"),
    ("SEPT.htm", "calendar-september", "The Monthly Calendar: September"),
    ("OCT.htm", "calendar-october", "The Monthly Calendar: October"),
    ("NOV.htm", "calendar-november", "The Monthly Calendar: November"),
    ("DEC.htm", "calendar-december", "The Monthly Calendar: December"),
    ("JAN.htm", "calendar-january", "The Monthly Calendar: January"),
    ("FEB.htm", "calendar-february", "The Monthly Calendar: February"),
    ("MAR.htm", "calendar-march", "The Monthly Calendar: March"),
    ("April.htm", "calendar-april", "The Monthly Calendar: April"),
    ("Proskomede.htm", "proskomede", "Proskomede"),
    ("sjcli.html", "liturgy-chrysostom", "The Divine Liturgy of St. John Chrysostom"),
    ("ThanksgivingPrayers.htm", "thanksgiving", "The Prayers of Thanksgiving"),
    ("Sbgli.htm", "liturgy-basil", "The Divine Liturgy of St. Basil the Great"),
    ("Presanct.htm", "liturgy-presanctified", "The Divine Liturgy of the Presanctified Gifts"),
    ("Trisagion.htm", "trisagion", "Supplement: The Trisagion Prayers"),
    ("psalm103.htm", "psalm-103", "Supplement: Psalm 103"),
    ("lordical.htm", "lamplighting-psalms", "Supplement: Lord, I Have Cried"),
    ("Vouchsafe.htm", "vouchsafe", "Supplement: Vouchsafe, O Lord"),
    ("Aposticha.htm", "aposticha", "Supplement: The Aposticha and St. Simeon’s Prayer"),
    ("Psalm33.htm", "psalm-33", "Supplement: Psalm 33"),
    ("Psalms19and20.htm", "psalms-19-20", "Supplement: Psalms 19 and 20"),
    ("6Psalms.htm", "six-psalms", "Supplement: The Six Psalms"),
    ("Kathisma17.htm", "kathisma-17", "Supplement: Kathisma 17"),
    ("Polyeleon.htm", "polyeleon", "Supplement: The Polyeleon"),
    ("Psalm50.htm", "psalm-50", "Supplement: Psalm 50"),
    ("Praises.htm", "praises", "Supplement: The Praises"),
    ("GreatDoxology.htm", "great-doxology", "Supplement: The Great Doxology"),
    ("1stHour.htm", "first-hour", "Supplement: The First Hour"),
    ("antiphn1.htm", "first-antiphon", "Supplement: The First Antiphon"),
    ("antiphn2.htm", "second-antiphon", "Supplement: The Second Antiphon"),
    ("ThirdAntiphon.htm", "third-antiphon", "Supplement: The Third Antiphon"),
]
CHAPTERS = [(src, f"{i:02d}-{name}", title) for i, (src, name, title) in enumerate(CHAPTERS)]
TARGET = {src.lower(): name for src, name, _ in CHAPTERS}

GLUED = {"sjcli.html", "Gvespers.htm", "Pvespers.htm"}

# Scanning and encoding errors, not wording: (pattern, replacement), on the plain text.
CORRECTIONS = [
    (r"\b0(?=,? [a-zA-Z])(?<!\d0)", "O"),    # "Bless the Lord, 0 my soul" (zero for O)
    (r"(?:\u00b5|&micro;)s\b", "'s"),         # "St. Vladimirµs"
    (r"&middot;(?=O come let us)", '"'),      # quotation marks
    (r"&ordm;", '"'),
    (r"O \|Saviour", "O Saviour"),
    (r"\s*\+{5,}[+ ]*$", ""),                 # ornament at the end of a line
    (r"marked with a cross \( \)", "marked with a cross (+)"),   # the sign was lost
]

# Blocks of web navigation, dropped (matched against the whole block).
NAVIGATION = [
    r"Back to the top of the page",
    r"Click .*\bback.? button .*",
    r"Return to",
]
RETURN_LINKS = {"psalm103.htm", "ThanksgivingPrayers.htm"}   # centered links back to the services

RED = {"#cc0000", "#ff0000", "#990000", "#ff6666", "#993366", "red"}

#: item: serial number of the <i> element, used only to separate glued cues
Run = namedtuple("Run", "text italic bold red href item")
Block = namedtuple("Block", "kind center runs broken anchor", defaults=[False, False])
# kind: p, rule, li, h1 … h6; broken: follows a <br>; anchor: has an <a name>


class PageParser(HTMLParser):
    """Turn a page into a flat list of Blocks."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self.runs = [], []
        self.italic = self.bold = self.center = self.skip = self.item = 0
        self.colors, self.href, self.heading, self.kind, self.p_center = [], None, None, "p", False
        self.broken = self.anchor = False

    def flush(self):
        if "".join(r.text for r in self.runs).strip():
            self.blocks.append(Block(self.heading or self.kind, bool(self.center) or self.p_center,
                                     self.runs, self.broken, self.anchor))
            self.broken = self.anchor = False
        self.runs = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("head", "title"):
            self.skip += 1
        elif tag == "body":
            self.skip = 0
        elif tag == "i":
            self.italic += 1
            self.item += 1
        elif tag == "b":
            self.bold += 1
        elif tag == "font":
            self.colors.append((a.get("color") or (self.colors[-1] if self.colors else "")).lower())
        elif tag == "a":
            self.href = a.get("href")
            self.anchor = self.anchor or "name" in a
        elif tag == "hr":
            self.flush()
            self.blocks.append(Block("rule", False, []))
        elif tag == "br":
            self.flush()
            self.broken = True
        elif tag in ("p", "li", "ul", "center", "blockquote") or re.fullmatch(r"h[1-6]", tag):
            self.flush()
            self.p_center = self.broken = False
            if tag == "center":
                self.center += 1
            elif tag == "p":
                self.p_center = (a.get("align") or "").lower() == "center"
                self.kind = "p"
            elif tag == "li":
                self.kind = "li"
            elif tag[0] == "h":
                self.heading = tag

    def handle_endtag(self, tag):
        if tag in ("head", "title"):
            self.skip = max(0, self.skip - 1)
        elif tag == "i":
            self.italic = max(0, self.italic - 1)
        elif tag == "b":
            self.bold = max(0, self.bold - 1)
        elif tag == "font" and self.colors:
            self.colors.pop()
        elif tag == "a":
            self.href = None
        elif tag in ("p", "li", "ul", "center", "blockquote", "body") or re.fullmatch(r"h[1-6]", tag):
            self.flush()
            self.p_center, self.kind = False, "p"
            if tag == "center":
                self.center = max(0, self.center - 1)
            elif tag[0] == "h":
                self.heading = None

    def handle_data(self, data):
        if not self.skip:
            red = bool(self.colors) and self.colors[-1] in RED
            self.runs.append(Run(re.sub(r"[\s\u00a0]+", " ", data), self.italic > 0, self.bold > 0, red,
                                 self.href, self.item if self.italic else 0))


def plain(runs) -> str:
    return re.sub(r"\s+", " ", "".join(r.text for r in runs)).strip()


# --------------------------------------------------------------------------- #
# Repairs
# --------------------------------------------------------------------------- #

def split_cues(block):
    """Separate centered cues glued to the end of a FrontPage paragraph (see GLUED)."""
    runs, cues = [r for r in block.runs if r.text], []
    while True:
        while runs and not runs[-1].text.strip():
            runs.pop()
        n = len(runs)
        while n and (runs[n - 1].item == runs[-1].item and runs[-1].item or not runs[n - 1].text.strip()):
            n -= 1
        cue = runs[n:]
        if not cue or not re.match(r"[A-Z]", plain(cue)):
            break
        cues.insert(0, Block("p", True, cue))
        runs = runs[:n]
    out = [Block("p", False, runs)] if plain(runs) else []
    if not out and len(plain(cues[0].runs)) > 60:       # a long rubric, not a cue
        cues[0] = cues[0]._replace(center=False)
    return out + cues


def join_wrapped(blocks):
    """Join calendar entries that were wrapped by hand with <br> and spaces."""
    out = []
    for b in blocks:
        if (b.broken and b.kind == "p" and out and out[-1].kind == "p"
                and re.search(r"[\w,]$", plain(out[-1].runs))):
            out[-1] = out[-1]._replace(runs=out[-1].runs + [out[-1].runs[-1]._replace(text=" ")] + b.runs)
        else:
            out.append(b)
    return out


def edit(runs, pattern, replacement):
    """re.sub over the joined text of the runs; new text takes the style of the old."""
    text = "".join(r.text for r in runs)
    owner = [i for i, r in enumerate(runs) for _ in r.text]
    parts, pos = [[] for _ in runs], 0
    for m in re.finditer(pattern, text):
        for k in range(pos, m.start()):
            parts[owner[k]].append(text[k])
        if m.end() > m.start():
            parts[owner[m.start()]].append(m.expand(replacement))
        pos = m.end()
    for k in range(pos, len(text)):
        parts[owner[k]].append(text[k])
    return [r._replace(text="".join(p)) for r, p in zip(runs, parts)]


TYPOGRAPHY = [
    (r" *\.(?: ?\.){2,}", "…"),
    (r"…(?=[A-Za-z])", "… "),
    (r"… +(?=[,;:.!?)])", "…"),
    (r"(^|[\s(\[—-])\"", r"\1“"),
    (r'"', "”"),
    (r"(^|[\s(\[“])'(?=\w)", r"\1‘"),
    (r"'", "’"),
    (r" *-- *(?=\S)", " — "),
    (r" +(?=[.,;:](?: |$))", ""),
    (r"  +", " "),
]


def tidy(runs):
    for pattern, replacement in CORRECTIONS + TYPOGRAPHY:
        runs = edit(runs, pattern, replacement)
    # spaces between two runs of one style belong to it; then join equal neighbors
    style = lambda r: r[1:5]
    runs = [r for r in runs if r.text]
    for i in range(1, len(runs) - 1):
        if not runs[i].text.strip() and style(runs[i - 1]) == style(runs[i + 1]):
            runs[i] = runs[i - 1]._replace(text=runs[i].text)
    # italic or bold on a mere comma or period follows the word before it
    for i in range(1, len(runs)):
        if re.fullmatch(r"[\s.,;:…]+", runs[i].text) and runs[i].red == runs[i - 1].red:
            runs[i] = runs[i]._replace(italic=runs[i - 1].italic, bold=runs[i - 1].bold)
    out = []
    for r in runs:
        if out and style(out[-1]) == style(r):
            out[-1] = out[-1]._replace(text=out[-1].text + r.text)
        else:
            out.append(r)
    return out


# --------------------------------------------------------------------------- #
# Markdown
# --------------------------------------------------------------------------- #

def wrap(before, text, after):
    """Put markers around text, leaving outer spaces outside them."""
    core = text.strip()
    if not core or not before:
        return text
    lead = text[: len(text) - len(text.lstrip())]
    return lead + before + core + after + text[len(text.rstrip()):]


def groups(runs, key):
    out = []
    for r in runs:
        if out and key(out[-1][-1]) == key(r):
            out[-1].append(r)
        else:
            out.append([r])
    return out


def link_target(href, source):
    if not href or href.startswith("#"):
        return None                       # inside the page: the reader has its own headings list
    name = TARGET.get(href.lower())
    if not name:
        sys.exit(f"{source}: link to unknown page {href}")
    return name + ".html"


def inline(runs, source, plain_text=False):
    out = ""
    for linked in groups(runs, lambda r: link_target(r.href, source)):
        s = ""
        for colored in groups(linked, lambda r: r.red):
            c = ""
            for r in groups(colored, lambda r: (r.italic, r.bold)):
                t = re.sub(r"([\\`*_\[\]+#=~^<>|])", r"\\\1", "".join(x.text for x in r))
                mark = "" if plain_text else "*" * (r[0].italic + 2 * r[0].bold)
                c += wrap(mark, t, mark)
            s += c if plain_text or not colored[0].red else wrap("=", c, "=")
        target = link_target(linked[0].href, source)
        out += wrap("[", s, f"]({target})") if target else s
    return re.sub(r"\s+", " ", out).strip()


def is_rule(block):
    return block.kind == "rule" or bool(re.fullmatch(r"(?:-+|\*+)(?: (?:-+|\*+))+|\++", plain(block.runs)))


def convert_page(source, html):
    if source == "sjcli.html":            # the diagram of the broken Bread, run into one line
        html, n = re.subn(r"<b>IC</b>\s*<b>NI(?:&nbsp;|\s)*KA</b>\s*<b>XC</b>",
                          "<center>IC</center><center>NI KA</center><center>XC</center>", html)
        assert n == 1, "sjcli.html: diagram not found"
    parser = PageParser()
    parser.feed(html)
    parser.close()
    parser.flush()
    blocks = parser.blocks
    if source == "index.html":
        blocks = preface(blocks)

    if TARGET[source.lower()][3:].startswith("calendar-"):
        blocks = join_wrapped(blocks)
    if source in GLUED:
        blocks = [x for b in blocks for x in (split_cues(b) if b.kind == "p" and b.center
                                               and plain(b.runs) not in ("IC", "NI KA", "XC") else [b])]

    out = []
    for b in blocks:
        if is_rule(b):
            if out and out[-1] != "---":
                out.append("---")
            continue
        text = plain(b.runs)
        if any(re.fullmatch(p, text, re.I) for p in NAVIGATION):
            continue
        if source in RETURN_LINKS and b.center and all(r.href for r in b.runs if r.text.strip()):
            continue
        if b.kind == "li" and all((r.href or "").startswith("#") for r in b.runs if r.text.strip()):
            continue                      # jump list
        runs = tidy(b.runs)
        if b.kind[0] == "h":
            out.append("#" * min(4, int(b.kind[1])) + " " + inline(runs, source, plain_text=True))
        elif b.center and (b.anchor or all(r.bold for r in runs if re.search(r"\w", r.text))):
            out.append("## " + inline(runs, source, plain_text=True))
        else:
            md = re.sub(r"^(\d+)\.(?= |$)", r"\1\\.", inline(runs, source))
            md = re.sub(r"^-(?= )", r"\\-", md)
            out.append("{{text_align=center}}\n" + md if b.center else md)
    while out and out[-1] == "---":
        out.pop()
    return "\n\n".join(out) + "\n"


def preface(blocks):
    """The front page: without its contents list, and not all in bold."""
    texts = [plain(b.runs) for b in blocks]
    start, end = texts.index("TABLE OF CONTENTS"), texts.index("Definitions")
    head = [b._replace(runs=[r._replace(bold=False) for r in b.runs]) for b in blocks[:start]]
    return head + blocks[end:]


def manifest() -> str:
    lines = ['<?xml version="1.0" encoding="UTF-8" ?>', "<bookdata>", "\t<head>"]
    lines += [f"\t\t<meta name={quoteattr(k)} content={quoteattr(v)}/>" for k, v in META]
    lines += ["\t</head>", "\t<manifest>"]
    lines += [f"\t\t<chapter file={quoteattr(f)} name={quoteattr(n)}/>" for _, f, n in CHAPTERS]
    return "\n".join(lines + ["\t</manifest>", "</bookdata>"]) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("source", type=Path, help="folder with the web pages (…/data/royster)")
    p.add_argument("--out", type=Path, default=Path(__file__).resolve().parent.parent / BOOK,
                   help=f"book folder to write (default: {BOOK}/ in this repository)")
    p.add_argument("--force", action="store_true", help="overwrite existing files")
    args = p.parse_args()

    found = {f.name for f in args.source.glob("*.htm*")}
    listed = {src for src, _, _ in CHAPTERS}
    if found != listed:
        sys.exit(f"missing pages: {sorted(listed - found)}; pages not in CHAPTERS: {sorted(found - listed)}")

    files = {Path("manifest.xml"): manifest()}
    for src, name, _ in CHAPTERS:
        files[Path("chapters") / (name + ".md")] = convert_page(src, (args.source / src).read_text(encoding="utf-8"))
    written = 0
    for rel, text in files.items():
        dst = args.out / rel
        if dst.exists() and not args.force:
            print(f"kept {dst} (use --force to overwrite)")
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(text, encoding="utf-8")
        written += 1
    print(f"{written} of {len(files)} files written to {args.out}")


if __name__ == "__main__":
    main()
