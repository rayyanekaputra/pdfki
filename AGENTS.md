# AGENTS.md

Guidance for AI coding agents working on **pdfki**.

## Project

pdfki is a personal PDF toolkit, built as a CLI. The long-term goal is a full suite of PDF tools (merge, split, OCR, and so on). The **current scope is `compress`, `check`** (an inspector) **and `extract`**. Don't add other features unless asked.

## Status

`compress`, `check` and `extract` are implemented and working. Stack (decided): Python 3.11+, pikepdf, Pillow, pyHanko and pdfminer.six, packaged as a uv project (see Layout below).

## `compress` command (decided)

```
pdfki compress berkas.pdf --quality 80        # "80%" is also accepted
pdfki compress berkas.pdf --size-max 1MB      # automatically picks the quality
pdfki compress a.pdf b.pdf *.pdf              # batch
pdfki compress berkas.pdf -o out.pdf
```

- **Output:** without `-o`, write `<name>.pdfki.pdf` next to the input (`berkas.pdf` → `berkas.pdfki.pdf`).
- **Batch:** accept multiple files and globs.
- **`--quality`:** accept `80` and `80%`.
- **`--size-max`:** search for the highest quality that fits. If the target can't be reached, give the closest result with a warning. Can't be combined with `--quality`.

- **`--no-images`:** leave images untouched and only clean up structure (unused resources, metadata, stream recompression, object streams). By default, images and structure are both compressed.
- **`-o` with several inputs:** treated as an output directory.
- **DPI:** derived from quality, with no `--dpi` flag (90+ → 300, 70+ → 200, 50+ → 150, 30+ → 110, otherwise 80).

### Implementation
- Skip images that are tiny, 1-bit or masks. Only replace an image when the new version is smaller.
- `--size-max` binary-searches the quality from 5 to 95.

## `check` command (decided)

```
pdfki check berkas.pdf            # full report
pdfki check *.pdf                 # batch
pdfki check berkas.pdf --trust rootca.crt   # also trust this root CA
```
- Read-only report, sections: **File** (path, size, SHA-256 + MD5), **Metadata** (info dict, dates with time zone, XMP + mismatch flag), **Security** (encryption, permissions), **Structure** (version, linearized, pages/sizes, objects, object streams, revisions, images, fonts, form fields, attachments, JavaScript, annotations), **Signatures**.
- Signatures are verified with pyHanko, offline (`allow_fetching=False`), trust list = the OS's TLS roots (`/etc/ssl/certs`, made for websites) plus any `--trust CERT` (PEM/DER, repeatable). The identity line names the list it used. Two separate points: **integrity** (changed since signing?) and **identity** (CA trusted?). Untrusted identity is yellow, not a failure (e.g. Indonesian CAs/e-meterai aren't in the default list).
- Status: VALID / VALID, UNTRUSTED / VALID, PARTIAL / INVALID. No signatures: "none" plus a hint that a visible signature may be a pasted image.
- Bundling Indonesia's root (Root CA Indonesia DS G1, Kominfo/Komdigi) is wanted but on hold: only add it from the official source with a verified fingerprint, never from a copy embedded in a PDF or an unofficial mirror.
- pyHanko's OS-trust fallback (`extra_trust_roots`) is deprecated; when it's removed, load the system bundle ourselves.
- Exit code 1 if any signature is INVALID or a file is unreadable, else 0. Password-locked files show what's readable.
- `check.py` returns a `Report` (sections of label/value/tone rows), so a future GUI or `--json` can reuse it. `--json` is deferred.
- pyHanko is imported lazily inside `cmd_check` (slow import).

## `extract` command (decided)

```
pdfki extract berkas.pdf                 # text + attachments -> ./extracts/berkas/
pdfki extract berkas.pdf --text          # or --attachments
pdfki extract suspicious.pdf --list      # list attachments + full SHA-256, write nothing
pdfki extract *.pdf -o out/              # out/<stem>/ per PDF
```
- Output: `./extracts/<stem>/` (`-o DIR` replaces `./extracts`), holding `<stem>.txt` (with `--- page N ---` separators) and `attachments/`. Never overwrite: an existing folder means `<stem>-2/` and so on. Nothing is created if there's nothing to extract.
- Text uses pdfminer.six (imported lazily), page by page; a failing page is reported and skipped. Pages with no text are flagged as probably scanned.
- Attachments come from the `/EmbeddedFiles` name tree **and** `/FileAttachment` page annotations, deduplicated.
- **Hostile input is expected.** Names are sanitised (base name only, no control/Windows-reserved characters, `CON` and similar get a `_` prefix, max 200 characters, duplicates get `-2`). Files are written with exclusive create, `O_NOFOLLOW`, mode 600. Decoding stops past 512 MB.
- **Defang:** `classify()` checks name and content (magic bytes, the zip listing, and a binwalk-style scan for a PE/ELF header at any offset); content wins. RISKY files are saved as `<name>.dontrun` and end with a closing warning ("Don't run them"). The RISKY categories: executables, scripts, shortcuts, Java/Android, macro Office files and all legacy OLE files, archives and disk images (never unpacked), nested PDFs, name/content mismatches, hidden executables. Note only: HTML/SVG/XML, RTF, unknown binaries.
- Exit code 1 if a file is unreadable or password-locked, else 0. RISKY files don't affect it.
- Deferred: OCR, `--password`, image extraction, unpacking archives, OLE macro parsing, a lower memory peak when hitting the 512 MB cap.

### Help output
- `pdfki` with no arguments prints the top-level help (exit 0).
- The top-level help lists every command with a short summary of its options and a few examples, so users don't need to dig into subcommand help.
- Each subcommand's help groups its options and ends with examples and notes (`RawDescriptionHelpFormatter`). Keep help text in sync whenever flags or behaviour change.
- Colour (`style.py`, no dependency): headings bold yellow, flags bold cyan, metavars magenta, defaults and `# comments` dim, command names bold green; key guarantees bold. Result lines: `ok` green, `error` bold red, `WARNING` yellow, savings bold green. Colour only on a TTY; `NO_COLOR` or `TERM=dumb` turn it off, `FORCE_COLOR` turns it on. Python 3.14's native argparse colour is disabled so the look is consistent.

## Open items (handoff, 2026-12-19)
- **Indonesian root CA:** waiting for the owner to supply the official `Root CA Indonesia DS G1` certificate. Then check its fingerprint against an official source and bundle it (e.g. `src/pdfki/roots/`, loaded by default alongside the system list).
- **Test files:** the e-meterai signed sample PDF was removed from the folder; ask for a signed sample when testing signature changes. For quick tests, make a throwaway CA and signed PDF with `cryptography` + pyHanko in the scratchpad.
- **.gitignore:** only `*.pdf` is ignored; the owner keeps other personal files (`.psd`, `.jpeg`) in the repo root. Never stage those; suggest ignoring them.
- **Deferred:** `check --json`; grayscale/bilevel conversion for scans in `compress`; faster `--size-max` (it recompresses everything on each step).
- **Next on the roadmap:** GUI (discuss the design first), then Windows.

## Layout
```
pyproject.toml           # uv project; entry point pdfki = pdfki.cli:main
src/pdfki/cli.py         # argparse, commands, help text
src/pdfki/common.py      # shared helpers (parse_quality, parse_size, human, expand_inputs)
src/pdfki/compress.py    # compression engine
src/pdfki/check.py       # inspector engine (pikepdf + pyhanko)
src/pdfki/extract.py     # text + attachment extraction, defanging (pdfminer.six)
src/pdfki/style.py       # ANSI colours + help formatter
```
- Develop: `uv run pdfki ...` (uv manages `.venv`). Add deps with `uv add`.
- Install on PATH: `uv tool install --editable .`; remove: `uv tool uninstall pdfki`.

## Roadmap
1. Specialise in compress (plus the `check` inspector and `extract`). **Current.**
2. GUI.
3. Windows support.

## Repo
- `.gitignore` ignores `*.pdf` (test files are often personal documents; never commit them), `.venv/`, `dist/` and `__pycache__/`.

## Principles

- **CLI first.** No GUI or web UI for now.
- **Never make a file worse.** If the compressed output is larger than the input, keep the original.
- **Never overwrite the input by default.** Write to a new file unless the user asks otherwise.
- **Report results.** Show the size before and after, and the percentage saved.
- **Build for the suite.** Structure the code so more commands (subcommands) can be added later, but don't build them ahead of time.

## Working style

- **Wait for "GO".** Don't build, edit code or restructure anything until the owner explicitly says "GO". An approved plan is not a GO. Read-only exploration and writing plans are fine before then.
- The owner often works in "discussion mode". When they say so, talk the idea through and don't write code. Don't interrupt with question pop-ups; let them type.
- **uv only.** Use uv for environments and packages (`uv run`, `uv add`, `uv sync`, `uv tool install`). Never use pip or create venvs by hand.
- The current plan lives in `PLAN.md`.
- **Commit every change** as its own focused commit once it works. Stage files by name (never `git add -A` with personal files lying around).
- Keep changes small and focused.
- Update this file when decisions are made (stack, commands, layout).
