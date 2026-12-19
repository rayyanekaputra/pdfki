"""pdfki command-line interface."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pikepdf

from . import __version__
from .common import expand_inputs, human, parse_quality, parse_size
from .compress import SUFFIX, compress_bytes, compress_to_size, output_path
from .style import (Formatter, bold, bold_cyan, bold_green, bold_red, cmd, cyan, dim,
                    green, heading, red, yellow)


def _err(tag: str, msg: str) -> None:
    print(f"{bold_red(tag, err=True)} {msg}", file=sys.stderr)


# ---------------------------------------------------------------- compress


def cmd_compress(args: argparse.Namespace) -> int:
    files = expand_inputs(args.files)
    skipped = [f for f in files if f.name.endswith(SUFFIX)]
    files = [f for f in files if not f.name.endswith(SUFFIX)]
    for f in skipped:
        print(f"{dim('skip ')} {f} {dim('(already a pdfki output)')}")
    if not files:
        print("pdfki: nothing to compress", file=sys.stderr)
        return 1

    many = len(files) > 1
    failures = 0
    total_in = total_out = 0

    for src in files:
        dst = output_path(src, args.output, many)
        if dst.resolve() == src.resolve():
            _err("error", f"{src}: output would overwrite the input")
            failures += 1
            continue
        try:
            before = src.stat().st_size
            warn = ""
            if args.size_max is not None:
                data, q, fits = compress_to_size(src, args.size_max)
                note = f"q={q}"
                if not fits:
                    warn = f"couldn't reach {human(args.size_max)}"
            else:
                data = compress_bytes(src, args.quality, images=not args.no_images)
                note = f"q={args.quality}"

            if len(data) >= before:
                data = src.read_bytes()
                note = "no savings, kept original"
            dst.write_bytes(data)
        except pikepdf.PasswordError:
            _err("error", f"{src}: encrypted PDF (password required)")
            failures += 1
            continue
        except Exception as e:  # noqa: BLE001
            _err("error", f"{src}: {e}")
            failures += 1
            continue

        after = len(data)
        total_in += before
        total_out += after
        pct = (1 - after / before) * 100 if before else 0
        line = (f"{green('ok   ')} {src} {dim('->')} {bold(dst)}  "
                f"{human(before)} {dim('->')} {bold(human(after))} {bold_green(f'(-{pct:.0f}%)')}  "
                f"{dim(f'[{note}]')}")
        if warn:
            line += f"  {yellow('WARNING:')} {warn}"
        print(line)

    if many and total_in:
        pct = (1 - total_out / total_in) * 100
        print(bold(f"total {human(total_in)} -> {human(total_out)} ") + bold_green(f"(-{pct:.0f}%)"))
    return 1 if failures else 0


# ---------------------------------------------------------------- check


_TONE = {"good": green, "warn": yellow, "bad": bold_red, "dim": dim, "": str}


def _status(value: str, tone: str) -> str:
    return {"good": bold_green, "warn": lambda t: bold(yellow(t)), "bad": bold_red}.get(tone, bold)(value)


def cmd_check(args: argparse.Namespace) -> int:
    from .check import inspect, load_certs  # pyhanko is slow to import; only load it here

    roots = []
    for t in args.trust or []:
        try:
            roots += load_certs(Path(t))
        except Exception as e:  # noqa: BLE001
            _err("error", f"--trust {t}: not a readable certificate ({e})")
            return 1
    files = expand_inputs(args.files)
    if not files:
        print("pdfki: nothing to check", file=sys.stderr)
        return 1
    bad = 0
    for i, src in enumerate(files):
        if i:
            print()
        try:
            rep = inspect(src, roots)
        except Exception as e:  # noqa: BLE001
            _err("error", f"{src}: {e}")
            bad += 1
            continue
        print(bold_cyan(f"== {src}"))
        for sec in rep.sections:
            print(heading(sec.title))
            for label, value, tone in sec.rows:
                if tone == "head":
                    print(f"  {bold(label)}  {bold(value)}")
                    continue
                indent = "    " if sec.title == "Signatures" and any(r[2] == "head" for r in sec.rows) else "  "
                shown = _status(value, tone) if label == "status" else _TONE.get(tone, str)(value)
                print(f"{indent}{dim(f'{label:<15}')}{shown}")
        if rep.invalid_signature or rep.unreadable:
            bad += 1
    return 1 if bad else 0


# ---------------------------------------------------------------- extract


def _pages(nums: list[int]) -> str:
    return ", ".join(map(str, nums[:15])) + (" ..." if len(nums) > 15 else "")


def cmd_extract(args: argparse.Namespace) -> int:
    from .extract import DEFANG, NOTE, RISKY, extract  # pdfminer is imported lazily inside

    files = expand_inputs(args.files)
    if not files:
        print("pdfki: nothing to extract", file=sys.stderr)
        return 1
    both = not (args.text or args.attachments)
    want_text, want_att = args.text or both, args.attachments or both
    if args.list:
        want_text, want_att = False, True

    bad = 0
    any_risky = False
    pad = "      "
    for src in files:
        try:
            r = extract(src, args.output, want_text, want_att, dry_run=args.list)
        except pikepdf.PasswordError:
            _err("error", f"{src}: encrypted PDF (password required)")
            bad += 1
            continue
        except Exception as e:  # noqa: BLE001
            _err("error", f"{src}: {e}")
            bad += 1
            continue

        if args.list:
            print(f"{bold(src)}  {dim(f'{r.pages} pages')}")
        elif r.outdir:
            print(f"{green('ok   ')} {src} {dim('->')} {bold(f'{r.outdir}/')}")
        else:
            print(f"{dim('skip ')} {src} {dim('(nothing to extract)')}")

        if want_text:
            if r.text_file:
                print(f"{pad}{dim('text        ')} {r.text_pages}/{r.pages} pages, "
                      f"{human(r.text_size)} {dim('->')} {r.text_file.name}")
            else:
                print(f"{pad}{dim('text        ')} {dim('none found')}")
            if r.empty_pages:
                which = "all pages have" if len(r.empty_pages) == r.pages else \
                    f"page{'s' if len(r.empty_pages) > 1 else ''} {_pages(r.empty_pages)} {'have' if len(r.empty_pages) > 1 else 'has'}"
                print(f"{pad}{' ' * 13}{yellow('WARNING:')} {which} no text "
                      f"(scanned? OCR not supported yet)")
            if r.failed_pages:
                print(f"{pad}{' ' * 13}{yellow('WARNING:')} couldn't read page(s) {_pages(r.failed_pages)}")

        if want_att:
            n = len(r.attachments)
            print(f"{pad}{dim('attachments ')} {n or dim('none')}{' found' if n else ''}")
            width = max((len(a.saved_as or a.raw_name) for a in r.attachments), default=0)
            for a in r.attachments:
                shown = a.saved_as or a.raw_name
                if a.error:
                    print(f"{pad}  {shown}  {bold_red('error')} {a.error}")
                    continue
                h = a.sha256 if args.list else a.sha256[:12] + "…"
                line = (f"{pad}  {shown:<{width}}  {human(a.size):>8}  {dim('sha256')} {h}  "
                        f"{dim(f'({a.source})')}")
                if a.verdict.level == RISKY:
                    line += f"  {bold(yellow('RISKY:'))} {a.verdict.reason}"
                    any_risky = True
                elif a.verdict.level == NOTE:
                    line += f"  {yellow('note:')} {a.verdict.reason}"
                print(line)

    if any_risky:
        print()
        if args.list:
            print(bold(yellow("WARNING: risky files found (e.g. .exe). Don't run them. "
                              f"Extracting would rename them with a {DEFANG} suffix.")))
        else:
            print(bold(yellow("WARNING: risky files found (e.g. .exe). Don't run them. "
                              f"They were renamed with a {DEFANG} suffix.")))
    return 1 if bad else 0


# ---------------------------------------------------------------- help text


def _top_help() -> str:
    f = cyan
    return f"""\
{heading("compress options:")}
  {f("-q, --quality")} N     image quality 1-100, "80" or "80%" {dim("(default: 75)")}
  {f("-s, --size-max")} SIZE target size, e.g. 500KB, 1MB; picks the quality for you
      {f("--no-images")}     keep images as-is, only clean up structure
  {f("-o, --output")} PATH   output file (or directory for several inputs)

{heading("examples:")}
  {cmd(f"pdfki compress berkas.pdf                 # -> berkas{SUFFIX}")}
  {cmd("pdfki compress berkas.pdf -q 60")}
  {cmd("pdfki compress berkas.pdf --size-max 1MB")}
  {cmd("pdfki compress *.pdf -o out/")}

{heading("check:")}
  report on a PDF: hashes, metadata, structure, and digital signatures
  (integrity + identity). Read-only.

{heading("check examples:")}
  {cmd("pdfki check berkas.pdf")}
  {cmd("pdfki check *.pdf")}
  {cmd("pdfki check berkas.pdf --trust rootca.crt")}

{heading("extract options:")}
      {f("--text")}          text only
      {f("--attachments")}   embedded files only (risky ones are renamed {bold(".dontrun")})
      {f("--list")}          list attachments with SHA-256, write nothing
  {f("-o, --output")} DIR    parent folder {dim("(default: ./extracts)")}

{heading("extract examples:")}
  {cmd("pdfki extract berkas.pdf          # -> extracts/berkas/")}
  {cmd("pdfki extract suspicious.pdf --list")}

run '{bold("pdfki <command> --help")}' for details.
"""


def _compress_help() -> str:
    c = cyan
    return f"""\
{heading("examples:")}
  {cmd(f"pdfki compress berkas.pdf                   # -> berkas{SUFFIX}, quality 75")}
  {cmd('pdfki compress berkas.pdf --quality 80      # "80%" also works')}
  {cmd("pdfki compress berkas.pdf --size-max 1MB    # highest quality that fits")}
  {cmd("pdfki compress berkas.pdf --no-images       # lossless structure cleanup only")}
  {cmd("pdfki compress berkas.pdf -o kecil.pdf      # pick the output name")}
  {cmd("pdfki compress a.pdf b.pdf *.pdf -o out/    # batch into a directory")}

{heading("quality -> image resolution:")}
  {c("90-100")} -> {c("300")} DPI    {c("70-89")} -> {c("200")} DPI    {c("50-69")} -> {c("150")} DPI
  {c("30-49")}  -> {c("110")} DPI    {c("1-29")}  ->  {c("80")} DPI

{heading("notes:")}
  - the input file is {bold("never overwritten")}.
  - if the result would be bigger, {bold("the original is kept")}.
  - --size-max searches quality 5-95; if the target can't be reached you
    get the closest result and a {yellow("warning")}.
  - sizes accept B, KB, MB, GB (e.g. 800KB, 1.5MB).
"""


def _check_help() -> str:
    return f"""\
{heading("report sections:")}
  {bold("File")}        path, size, SHA-256 and MD5 hashes
  {bold("Metadata")}    title, author, creator app, producer, created/modified dates, XMP
  {bold("Security")}    encryption and permissions
  {bold("Structure")}   PDF version, pages and sizes, objects, revisions, images,
              fonts, form fields, attachments, JavaScript, annotations
  {bold("Signatures")}  signer, time, reason, coverage, integrity and identity

{heading("examples:")}
  {cmd("pdfki check berkas.pdf              # full report")}
  {cmd("pdfki check *.pdf                   # one report per file")}
  {cmd("pdfki check berkas.pdf --trust rootca.crt  # also trust this root CA")}
  {cmd("pdfki check berkas.pdf | less -R    # page through it, keeping colour")}

{heading("signature status:")}
  {bold_green("VALID")}             intact, covers the file, signer trusted
  {bold(yellow("VALID, UNTRUSTED"))}  intact, but the signer's CA isn't in the trust list
                    (common for local CAs such as Indonesia's; not a failure)
  {bold(yellow("VALID, PARTIAL"))}    intact, but content was changed after signing
  {bold_red("INVALID")}           the document changed since signing, or the signature is broken

{heading("notes:")}
  - {bold("never modifies")} the file. Checks run offline (no certificate fetching).
  - identity is checked against the system trust list (/etc/ssl/certs, made for
    websites, so most document-signing CAs aren't in it) plus any --trust roots.
    Only pass --trust a root you got from its official source.
  - "revisions" above 1 means the file was edited after it was first saved.
  - a pasted image of a handwritten signature is not a digital signature.
  - exit code 1 if any signature is INVALID or a file can't be read, else 0.
"""


def _extract_help() -> str:
    return f"""\
{heading("layout:")}
  extracts/
    berkas/
      berkas.txt            {dim('# text, "--- page N ---" between pages')}
      attachments/
        invoice.xlsx
        payload.exe{bold(".dontrun")}   {dim("# risky file, defanged")}

{heading("examples:")}
  {cmd("pdfki extract berkas.pdf                # text + attachments")}
  {cmd("pdfki extract berkas.pdf --text         # text only")}
  {cmd("pdfki extract berkas.pdf --attachments  # attachments only")}
  {cmd("pdfki extract suspicious.pdf --list     # look before extracting")}
  {cmd("pdfki extract *.pdf -o out/             # batch, into out/<name>/")}

{heading("attachments are treated as hostile:")}
  - found in the document's embedded-file list {bold("and")} in page paperclip annotations.
  - each file is identified by its {bold("content")} (magic bytes), not just its name.
  - {bold(yellow("RISKY"))} files are saved as {bold("<name>.dontrun")}: executables, scripts,
    shortcuts, Java/Android, Office macros and legacy Office, archives and disk
    images, nested PDFs, a name that lies about the content (foto.jpg that is
    an .exe), and executables hidden inside another file.
  - {yellow("note")} only: HTML/SVG/XML (may carry scripts), RTF, unknown binaries.
  - {bold("nothing is ever executed or unpacked")}; files are saved without the exec
    bit, names are sanitised, and decoding stops past 512 MB.
  - {bold("Don't run extracted files you don't trust")}; look up the SHA-256 first
    (e.g. on VirusTotal).

{heading("notes:")}
  - {bold("nothing is overwritten")}: if extracts/berkas/ exists, extracts/berkas-2/ is used.
  - pages with no text are probably scans; OCR is not supported yet.
  - exit code 1 if a file can't be read (or needs a password), else 0.
"""


# ---------------------------------------------------------------- main


# Python 3.14+ colours argparse help itself; we do our own, consistently.
_NO_NATIVE = {"color": False} if sys.version_info >= (3, 14) else {}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        **_NO_NATIVE,
        prog="pdfki",
        usage="pdfki <command> [options] FILE...",
        description=f"{bold('pdfki')}: personal PDF toolkit.",
        epilog=_top_help(),
        formatter_class=Formatter,
    )
    parser.add_argument("-V", "--version", action="version", version=f"pdfki {__version__}")
    sub = parser.add_subparsers(dest="command", title="commands", metavar="{compress,check,extract}")

    c = sub.add_parser(
        "compress",
        help="shrink PDFs (images + structure)",
        usage="pdfki compress FILE... [-q N | -s SIZE] [--no-images] [-o PATH]",
        description="Compress one or more PDFs. Images are downsampled and "
                    "re-encoded, and the file structure is cleaned up.",
        epilog=_compress_help(),
        formatter_class=Formatter,
        **_NO_NATIVE,
    )
    c.add_argument("files", nargs="+", metavar="FILE",
                   help="PDF files or glob patterns (e.g. *.pdf)")
    mode = c.add_argument_group("quality (pick one)").add_mutually_exclusive_group()
    mode.add_argument("-q", "--quality", type=parse_quality, default=75, metavar="N",
                      help="image quality 1-100, e.g. 80 or 80%% (default: 75)")
    mode.add_argument("-s", "--size-max", type=parse_size, metavar="SIZE",
                      help="max output size, e.g. 500KB or 1MB; "
                           "quality is chosen automatically")
    other = c.add_argument_group("other options")
    other.add_argument("--no-images", action="store_true",
                       help="leave images untouched; only remove unused objects/"
                            "metadata and recompress streams")
    other.add_argument("-o", "--output", metavar="PATH",
                       help="output file, or directory when given several inputs "
                            f"(default: <name>{SUFFIX} next to each input)")
    c.set_defaults(func=cmd_compress)

    k = sub.add_parser(
        "check",
        help="inspect PDFs: hashes, metadata, structure, signatures",
        usage="pdfki check FILE... [--trust CERT]",
        description="Report what's inside one or more PDFs, and verify digital signatures.",
        epilog=_check_help(),
        formatter_class=Formatter,
        **_NO_NATIVE,
    )
    k.add_argument("files", nargs="+", metavar="FILE",
                   help="PDF files or glob patterns (e.g. *.pdf)")
    k.add_argument("--trust", action="append", metavar="CERT",
                   help="also trust this root certificate (PEM or DER); repeatable")
    k.set_defaults(func=cmd_check)

    x = sub.add_parser(
        "extract",
        help="pull out text and embedded files (risky ones defanged)",
        usage="pdfki extract FILE... [--text] [--attachments] [--list] [-o DIR]",
        description="Extract the text and the attached files from one or more PDFs.",
        epilog=_extract_help(),
        formatter_class=Formatter,
        **_NO_NATIVE,
    )
    x.add_argument("files", nargs="+", metavar="FILE",
                   help="PDF files or glob patterns (e.g. *.pdf)")
    what = x.add_argument_group("what to extract (default: both)")
    what.add_argument("--text", action="store_true", help="text, one file per PDF")
    what.add_argument("--attachments", action="store_true",
                      help="embedded files; risky ones get a .dontrun suffix")
    outg = x.add_argument_group("output")
    outg.add_argument("-o", "--output", metavar="DIR",
                      help="parent folder; each PDF gets DIR/<name>/ (default: ./extracts)")
    outg.add_argument("--list", action="store_true",
                      help="only list attachments (type, size, full SHA-256); write nothing")
    x.set_defaults(func=cmd_extract)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
