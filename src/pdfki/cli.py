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
    sub = parser.add_subparsers(dest="command", title="commands", metavar="{compress,check}")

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
