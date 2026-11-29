#!/usr/bin/env python3
"""
Prepare the PDF scans that the library links to.

Most scans in this library are PDFs that ponomar.net already serves from /data/ and
/files/ (library.toml: file = "/data/…").  Those only need to be *linearized* where
they are, which is lossless (qpdf rewrites the file's structure, not its images or
text), so the old links keep working and now open quickly in the viewer:

    python scripts/prepare_pdf.py --in-place --web-root /path/to/public_html          # every /… volume
    python scripts/prepare_pdf.py --in-place --web-root /path/to/public_html --check  # which still need it
    python scripts/prepare_pdf.py --in-place --input some/file.pdf                    # given files

Files that are already linearized are left alone.  Run it on the server (or on the
copy that is uploaded to it).

The rest of this script is the same as in slavonic/cu-md-sandbox: for every PDF volume in library.toml that has a ``source`` (a DJVU or PDF scan,
e.g. on minei.ru), this script downloads the scan, converts DJVU to PDF,
downsamples the page images with Ghostscript and *linearizes* the result
("fast web view").  A linearized PDF served by a web server that supports HTTP
range requests (Apache and nginx do by default) lets pdf.js open page 600 of a
900-page book without downloading the whole file.

    python scripts/prepare_pdf.py --out /var/www/maktabah/pdf            # all volumes
    python scripts/prepare_pdf.py --out pdf Chasoslov1991 Tipikon         # some books
    python scripts/prepare_pdf.py --out pdf --check                       # what is there
    python scripts/prepare_pdf.py --out pdf --input scans/Tipikon.djvu    # a local file

``--input`` takes local DJVU or PDF files instead of library.toml; each is
written to OUT under the same name with a .pdf extension.

Needs: ``ddjvu`` (package djvulibre-bin) for DJVU sources, ``gs`` and ``qpdf``.
    sudo apt install djvulibre-bin ghostscript qpdf

After converting, set ``offset`` in library.toml for each volume: open the PDF,
find the page that carries printed page number 1 (or the first number used in
the <<…>> tags) and enter (its PDF page index − that number).
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib  # type: ignore

HERE = Path(__file__).resolve().parent


def need(tool, package):
    if not shutil.which(tool):
        sys.exit(f"'{tool}' was not found. Install it first, e.g.: sudo apt install {package}")


def page_count(pdf: Path) -> str:
    try:
        return subprocess.run(["qpdf", "--show-npages", str(pdf)], check=True, capture_output=True, text=True).stdout.strip()
    except Exception:
        return "?"


def download(url: str, dest: Path):
    print(f"    downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "ponomar-maktabah/1.0"})
    with urllib.request.urlopen(req) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f, length=1 << 20)


def size(path: Path) -> str:
    return f"{path.stat().st_size / 2**20:.1f} MB"


def downsample(src: Path, dest: Path, dpi: int, qfactor: float, gray: bool):
    """Re-encode every page image as JPEG at most `dpi`.

    Ghostscript's presets keep lossless (Flate) images and pass existing JPEGs
    through untouched unless they are 1.5× over the target resolution, which
    left ddjvu's output hundreds of MB.  So force JPEG, recompression and a
    downsampling threshold of 1.0.
    """
    cmd = ["gs", "-sDEVICE=pdfwrite", "-dCompatibilityLevel=1.5", "-dNOPAUSE", "-dBATCH", "-dQUIET",
           "-dPDFSETTINGS=/ebook", "-dPassThroughJPEGImages=false"]
    for kind in ("Color", "Gray"):
        cmd += [f"-dDownsample{kind}Images=true", f"-d{kind}ImageResolution={dpi}",
                f"-d{kind}ImageDownsampleThreshold=1.0", f"-d{kind}ImageDownsampleType=/Bicubic",
                f"-dAutoFilter{kind}Images=false", f"-d{kind}ImageFilter=/DCTEncode"]
    if gray:
        cmd += ["-sColorConversionStrategy=Gray", "-dProcessColorModel=/DeviceGray"]
    jpeg = f"<< /QFactor {qfactor} /Blend 1 /HSamples [2 1 1 2] /VSamples [2 1 1 2] >>"
    cmd += [f"-sOutputFile={dest}",
            "-c", f"<< /ColorImageDict {jpeg} /GrayImageDict {jpeg} >> setdistillerparams",
            "-f", str(src)]
    subprocess.run(cmd, check=True)


def is_linearized(pdf: Path) -> bool:
    r = subprocess.run(["qpdf", "--check-linearization", str(pdf)], capture_output=True, text=True)
    return r.returncode == 0 and "no linearization errors" in r.stdout


def linearize_in_place(pdf: Path, check: bool):
    print(f"{pdf}")
    if not pdf.is_file():
        print("    not found")
        return
    if is_linearized(pdf):
        print(f"    already linearized ({page_count(pdf)} pages, {size(pdf)})")
        return
    if check:
        print(f"    NOT linearized ({page_count(pdf)} pages, {size(pdf)})")
        return
    # write next to the original, then swap it in, so a failure never leaves half a file
    tmp = pdf.with_name("." + pdf.name + ".linearizing")
    r = subprocess.run(["qpdf", "--linearize", str(pdf), str(tmp)])  # 3 = done, with warnings
    if r.returncode not in (0, 3) or not tmp.exists():
        tmp.unlink(missing_ok=True)
        print("    qpdf failed; the file was not changed")
        return
    shutil.copymode(pdf, tmp)
    tmp.replace(pdf)
    print(f"    linearized: {page_count(pdf)} pages, {size(pdf)}")


def convert(src: Path, out: Path, args):
    # The raw DJVU → PDF output can be several GB, so work next to `out`
    # rather than in /tmp, which is often small.
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".prepare-") as tmp:
        tmp_pdf = Path(tmp) / "raw.pdf"
        if src.suffix.lower() == ".djvu":
            need("ddjvu", "djvulibre-bin")
            print("    converting DJVU → PDF (this can take a few minutes)")
            subprocess.run(["ddjvu", "-format=pdf", f"-quality={args.quality}", "-verbose", str(src), str(tmp_pdf)], check=True)
        else:
            tmp_pdf = src
        if args.dpi:
            small_pdf = Path(tmp) / "small.pdf"
            print(f"    downsampling to {args.dpi} dpi ({size(tmp_pdf)} before)")
            downsample(tmp_pdf, small_pdf, args.dpi, args.jpeg_q, args.gray)
            tmp_pdf = small_pdf
        print("    linearizing for fast web view")
        # qpdf exits with 3 when it succeeded with warnings
        r = subprocess.run(["qpdf", "--linearize", "--object-streams=generate", str(tmp_pdf), str(out)])
        if r.returncode not in (0, 3):
            raise subprocess.CalledProcessError(r.returncode, "qpdf")
    print(f"    done: {page_count(out)} pages, {size(out)}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("books", nargs="*", help="book folders (default: every book with a PDF source)")
    p.add_argument("--out", type=Path, help="folder the site serves as pdf/")
    p.add_argument("--in-place", action="store_true",
                   help="only linearize, losslessly and in place: the --input files, or every volume "
                        "in library.toml whose file starts with / (found under --web-root)")
    p.add_argument("--web-root", type=Path, help="the server's document root, for file = \"/data/…\" volumes")
    p.add_argument("--config", type=Path, default=HERE / "library.toml")
    p.add_argument("--cache", type=Path, default=Path.home() / ".cache" / "maktabah" / "sources",
                   help="where downloaded originals are kept (default: %(default)s)")
    p.add_argument("--input", type=Path, nargs="+", metavar="FILE",
                   help="convert these local DJVU/PDF files instead of the library.toml sources")
    p.add_argument("--quality", type=int, default=85, help="ddjvu JPEG quality for DJVU conversion (default: %(default)s)")
    p.add_argument("--dpi", type=int, default=150,
                   help="downsample page images to this resolution; 0 skips Ghostscript (default: %(default)s)")
    p.add_argument("--jpeg-q", type=float, default=0.9,
                   help="Ghostscript JPEG QFactor: higher is smaller, 0.76 is sharper (default: %(default)s)")
    p.add_argument("--gray", action="store_true", help="convert pages to grayscale (red rubrics turn gray)")
    p.add_argument("--force", action="store_true", help="rebuild PDFs that already exist")
    p.add_argument("--check", action="store_true", help="only report which PDFs exist and their page counts")
    args = p.parse_args(argv)

    if args.in_place:
        need("qpdf", "qpdf")
        if args.input:
            files = args.input
        else:
            if not args.web_root:
                p.error("--in-place needs --input FILE… or --web-root DIR")
            with open(args.config, "rb") as f:
                config = tomllib.load(f)
            files = [args.web_root / v["file"].lstrip("/")
                     for bid, cfg in config.get("books", {}).items() if not args.books or bid in args.books
                     for v in cfg.get("pdf", []) if v.get("file", "").startswith("/")]
        for pdf in files:
            linearize_in_place(pdf, args.check)
        return
    if not args.out:
        p.error("--out is required (or use --in-place)")

    if not args.check:
        need("qpdf", "qpdf")
        if args.dpi:
            need("gs", "ghostscript")
    args.out.mkdir(parents=True, exist_ok=True)

    if args.input:
        for src in args.input:
            out = args.out / (src.stem + ".pdf")
            print(f"{src}")
            if not src.is_file():
                print("    not found")
            elif out.resolve() == src.resolve():
                print("    output would overwrite the input; choose another --out")
            elif out.exists() and not args.force:
                print(f"    already there ({page_count(out)} pages); use --force to rebuild")
            else:
                convert(src, out, args)
        return

    with open(args.config, "rb") as f:
        config = tomllib.load(f)
    args.cache.mkdir(parents=True, exist_ok=True)

    for bid, cfg in config.get("books", {}).items():
        if args.books and bid not in args.books:
            continue
        for vol in cfg.get("pdf", []):
            if not vol.get("file") or vol["file"].startswith("/"):
                continue  # archive.org items, and files already on the server (see --in-place)
            out = args.out / vol["file"]
            print(f"{bid}: {vol['file']}")
            if args.check:
                print(f"    {'present, ' + page_count(out) + ' pages' if out.exists() else 'MISSING'}; offset = {vol.get('offset', 0)}")
                continue
            if out.exists() and not args.force:
                print(f"    already there ({page_count(out)} pages); use --force to rebuild")
                continue
            src_url = vol.get("source")
            if not src_url:
                print("    no 'source' in library.toml — put the PDF there by hand")
                continue
            src = args.cache / Path(src_url).name
            if not src.exists():
                download(src_url, src)
            convert(src, out, args)


if __name__ == "__main__":
    main()
