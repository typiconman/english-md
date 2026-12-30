# Library website builder

These scripts turn the Markdown books in this repository into a static, mobile-friendly
website, the English counterpart of the
[Ponomar Library of Liturgical Texts](https://www.ponomar.net/maktabah/). They are the
same pipeline and design as in
[slavonic/cu-md-sandbox](https://github.com/slavonic/cu-md-sandbox/tree/master/scripts),
set up for English texts.

```
scripts/
  build_library.py   build the whole site (or some books)
  cumd_web.py        Markdown → HTML: the cumd rules + page links, notes, images
  library.toml       catalog: every book, front-page sections, scans and links
  prepare_pdf.py     linearize the PDF scans (fast web view)
  extract_text.py    OCR a scan and draft its Markdown chapters
  convert_royster.py convert the old web pages of Royster's Priest's Service Book
  i18n.py            interface strings
  templates/         Jinja2 page templates
  static/            CSS and JavaScript (copied to assets/)
  fonts/             EB Garamond (SIL Open Font License), self-hosted
  tests/             pytest tests for the converter
```

`cumd_web.py` is identical to the Church Slavonic repository's (the tests here add English
cases), so a fix in one can be copied to the other as is.

## Build

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r scripts/requirements.txt
python scripts/build_library.py                     # → _site/
python -m http.server -d _site 8000                 # → http://localhost:8000
```

* `python scripts/build_library.py MenaionLambertsenSeptember` rebuilds only that book
  (the front page is always rebuilt).
* `--out DIR` chooses the output folder (default `_site/`).
* `--fonts-dir DIR` self-hosts another folder of `*.woff2` files named
  `Family-Regular.woff2`, `Family-Italic.woff2`, `Family-Bold.woff2`, `Family-BoldItalic.woff2`
  (default `scripts/fonts/`); `--fonts-css URL` links a font stylesheet instead.
  The faces offered in the reader are listed in `TYPEFACES` in `build_library.py`.
* `--base-url https://…/` also writes `sitemap.xml`.
* `--fetch-pdfjs` downloads the pdf.js scan viewer once (needed as soon as a book has a
  PDF on our server).
* `--web-root DIR` checks that the `/data/…` and `/files/…` PDFs exist in DIR (a copy of
  the server's `public_html`); missing ones are reported and get no links.

At the end the build lists things to fix in the sources (indented lines that Markdown
shows as code, doubled `==`, images that are not in the repository, chapter files
missing from `manifest.xml`).

## What the converter does

All rules of [`cumd`](https://github.com/slavonic/cumd) are used as they are, in its
“simplified” mode, which writes ordinary `<span class="red">` etc., so text copied from
the site keeps its red in Word. The ones the English texts use:

| Markdown | HTML |
|---|---|
| `*rubric*`, `**Be It Known:**` | italic, bold |
| `=He=` | red text |
| `{{text_align=center}}` | `style="text-align:center"` (kept when pasting into Word) |
| `\[Ps. 45: 2\]`, `\(28:10-17\)` | `[Ps. 45: 2]`, `(28:10-17)` |

`cumd_web.py` also understands page tags (`<<25>>`), notes (`[[…]]`) and images, as
described in the Church Slavonic repository; none of the books here use them yet.

## Books, scans and links

Most of the books on the old [english.html](https://www.ponomar.net/english.html) page are
scans without text. They are listed in `library.toml` only, with no folder; their book page
shows the scans and any links (errata etc.) and says the text is not here yet. The comments
at the top of `library.toml` describe every field. A scan volume is one of:

* `file = "/data/hapgood.pdf"`: a PDF on www.ponomar.net. It opens in the library's own
  viewer, beside the text on wide screens. pdf.js can only open PDFs from the server it
  runs on, so **the library must be served from www.ponomar.net**. The existing files are
  used where they are, so old links to them keep working.
* `archive = "gbn1_20240904"`: an Internet Archive item. These are under copyright, so the
  library only links to archive.org and never copies or embeds them.

### Making the PDFs open quickly

None of the PDFs in `/data/` and `/files/` is *linearized*, so the viewer has to download
the whole file (88 MB for the Festal Menaion) before it shows a page. Linearizing only
reorders the file and changes no image or text. Run it once on the server, and again for
new PDFs:

```bash
python3 scripts/prepare_pdf.py --in-place --web-root /path/to/public_html --check   # what needs it
python3 scripts/prepare_pdf.py --in-place --web-root /path/to/public_html           # do it
```

It needs `qpdf` and skips files that are already linearized. The web server must answer
HTTP range requests (Apache and nginx do).

### Adding the text later

1. Make a folder named exactly like the `library.toml` entry (e.g. `LentenTriodion/`), with
   `manifest.xml` and `chapters/*.md`. The book keeps its URL; "Read" appears next to the scans.
2. Put `<<page>>` tags in the chapters (see the Church Slavonic repository) and set each
   volume's `offset` so that the tags open the right scan page. For multi-volume books set
   `from_chapter`. Tags in a book whose volume is on archive.org link to that page there.
3. While the text is unproofread OCR, set `text = "ocr"` in `library.toml`; the book page
   then says so. Keep raw OCR output (e.g. `*.words.tsv`) in the book's `ocr/` folder.

Where to get text, from least to most work:

* PDFs made from Word or LibreOffice (Coverdale and Asser Psalters, Biblical Odes,
  Paraclesis, Mother Mary's Weekday Octoechos): `pdftotext -layout`, then clean up.
* Scans that already have an OCR text layer (Hapgood, Lenten Triodion, the General Menaia,
  Order of Divine Services, Jordanville prayer book, Menaion appendices, Mother Mary's
  Sunday Octoechos): extract it the same way, then proofread.
* Royster's *Priest's Service Book* was already HTML (`/data/royster/`): converted with
  `convert_royster.py`.
* Image-only scans: OCR them, e.g. with `ocrmypdf` or Tesseract.
* archive.org items: archive.org has usually OCR'd them already (`<id>_djvu.txt`,
  `<id>_hocr.html`), and `<id>_page_numbers.json` maps printed page numbers to scan pages,
  which gives the `offset`. These books are under copyright, so check permission before
  publishing their text here.

### Drafting chapters from a scan

For a scan with no usable text layer (or a poor one), `extract_text.py` runs Tesseract and
turns the result into chapters with page tags, headings and italic rubrics. It needs
`pdftoppm` (poppler-utils) and `tesseract`.

```bash
python3 scripts/extract_text.py ocr   BOOK --pdf scan.pdf --pages 2-18   # → BOOK/ocr/pNNN.tsv
python3 scripts/extract_text.py draft BOOK                               # → BOOK/chapters/*.md
```

Page ranges, chapter names, the page offset and corrections go in `BOOK/ocr/extract.toml`
(see the top of the script, and `MenaionLambertsenAppendices/ocr/extract.toml` for an
example). `draft` never overwrites a chapter without `--force`; use `--out DIR` to draft
again elsewhere and compare. Running heads and footers are cut off by height, so check
`top` and `bottom` for each new book. Proofread the result.

## Adding a book

Add the folder with `manifest.xml` and `chapters/*.md` (and, if you have one, `cover.png`).
It appears under “Other books” until you give it an entry in `library.toml`. A book with
only scans or links needs just the `library.toml` entry.

## Automatic builds

`.github/workflows/build-site.yml` tests the converter and builds the site on every push to
`master`; the built site can be downloaded from the run's artifacts. When the `DEPLOY_*`
secrets are set, it also rsyncs the site to the server (leaving `pdf/` alone). Set the
repository variable `SITE_URL` to get a `sitemap.xml`.
