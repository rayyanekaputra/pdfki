# pdfki: set up the development foundation

> **Status: done** (2026-12-19). Decisions: `--json` deferred; SHA-256 + MD5. Follow-up (also done): `check --trust CERT`; bundling Indonesia's root is on hold (see AGENTS.md, Open items).

## Context
`compress` works, but pdfki is still a single `uv run --script` file that you have to call by path. You want:
- uv as the only environment and package manager, so no manual venvs and no pip;
- pdfki installed on PATH like a binary, and removable just as easily;
- a more colourful, emphasised help;
- the roadmap recorded.

Scope stays **compress only**.

## Changes

### 1. Turn it into a uv project (replaces the single script)
`uv tool install` needs a real package; a PEP 723 script can't be installed. New layout:
```
pyproject.toml          # [project] name=pdfki, requires-python>=3.11, deps pikepdf, pillow
                        # [project.scripts] pdfki = "pdfki.cli:main"
                        # build backend: uv_build (hatchling if that turns out to be a problem)
uv.lock                 # committed
src/pdfki/__init__.py   # __version__
src/pdfki/compress.py   # moved unchanged: parse_quality, parse_size, human, dpi_for_quality,
                        # _recompress_image, compress_bytes, compress_to_size,
                        # expand_inputs, output_path
src/pdfki/style.py      # new: ANSI colour helpers (see 3)
src/pdfki/cli.py        # main(), cmd_compress, help text (moved from pdfki)
```
- Delete the old `pdfki` script, since `git mv` keeps its history in `cli.py`. Behaviour and flags stay the same.
- Development: `uv run pdfki compress x.pdf` (uv creates and syncs `.venv` itself).

### 2. Install and uninstall
- Install: `uv tool install .` from the repo, or `uv tool install --editable .` so edits apply straight away. This puts `pdfki` in `~/.local/bin`.
- Uninstall: `uv tool uninstall pdfki`.
- Update: `uv tool upgrade pdfki`, or reinstall.
- Documented in a short `README.md` and in AGENTS.md. No custom installer code.

### 3. Colourful help and output (`style.py`, no new dependency)
- Small helpers: `bold`, `dim`, `cyan`, `green`, `yellow`, `red`, `magenta`. Colour is on only when stdout is a TTY, `NO_COLOR` is unset and `TERM` isn't `dumb`; `FORCE_COLOR` overrides. Piped output stays plain.
- A custom `HelpFormatter` subclass (based on `RawDescriptionHelpFormatter`):
  - section headings (`usage:`, `commands:`, `quality (pick one):`, `examples:`, `notes:`): **bold yellow**;
  - flags (`-q, --quality`): **bold cyan**, metavars (`N`, `SIZE`): magenta;
  - defaults and `(default: 75)`: dim;
  - command names: bold green.
- Epilogs (TOP_HELP, COMPRESS_HELP) are built with the helpers:
  - commands: bold;
  - `# comments`: dim;
  - DPI table: cyan numbers;
  - "never overwritten" and "original is kept": bold.
- Result lines are coloured too:
  - `ok`: green, `skip`: dim, `error`: red bold, `WARNING`: yellow;
  - savings percentage: bold green;
  - `total` line: bold.

### 4. AGENTS.md updates
- Stack: a uv project with a src layout and the `pdfki` entry point, replacing the "single uv script" section.
- Install and uninstall commands, and the dev workflow (`uv run`, `uv add`). Never use pip or a manual venv.
- Help style: colours, and the TTY/`NO_COLOR` rules.
- **Roadmap:** (1) specialise in compress (current), (2) GUI, (3) Windows support. No other commands until asked.
- Commit the pending AGENTS.md diff together with these changes.

### 5. New command: `pdfki check` (PDF inspector)
A read-only report on what's inside a PDF: file identity, metadata, structure and signatures.
```
pdfki check berkas.pdf            # full report
pdfki check *.pdf                 # batch, one report per file
pdfki check berkas.pdf --json     # machine-readable output
```
Report sections, each with a coloured heading:
- **File:** path, size, SHA-256 and MD5 hashes, PDF version, linearized (yes/no).
- **Metadata:**
  - from the document info dictionary: title, author, subject, keywords, creator app, producer, created date and modified date (shown as human-readable dates with time zone);
  - XMP metadata, if present, with any mismatch against the info dictionary flagged.
- **Security:** encrypted (yes/no) and the algorithm; permissions (print, copy, edit).
- **Structure:**
  - page count and page sizes (A4, Letter or mm), grouped when they repeat;
  - number of objects, whether object streams are used, and the number of incremental updates (revisions);
  - number of images (with total bytes and the largest image's DPI), fonts (embedded or not), form fields, attachments, JavaScript and annotations.
- **Signatures:**
  - for each digital signature: field name, page, signer (certificate subject), signing time, reason and location, signature type (`/SubFilter`), and whether it covers the whole file;
  - verification with **pyHanko** (new dependency), on two separate points:
    - **integrity:** whether the document has changed since signing (works offline): VALID / INVALID;
    - **identity:** whether the signer's certificate chains to a default trusted root: "trusted", or "identity not verified" (yellow, not a failure);
  - no `--trust` option for now; add one later only if needed.
  - if there are none: "no digital signatures", plus a hint that a visible signature may only be a pasted image.

Behaviour:
- Read-only: never modifies the file.
- Exit codes: 0 when the file was read and no signature is invalid, 1 when a signature is invalid or the file can't be read.
- Encrypted files: show what's readable without the password and say that the rest is locked.
- Help follows the same style.
- AGENTS.md scope becomes "compress + check".

Open questions:
1. Is `--json` wanted now, or later (it would be useful for the GUI)?
2. Hashes: SHA-256 only, or SHA-256 + MD5?

## Verification
- `uv sync`, then `uv run pdfki` (top help in colour, exit 0), `uv run pdfki compress --help`, and `uv run pdfki | cat` (no escape codes).
- `NO_COLOR=1 uv run pdfki` gives plain output.
- Run `uv run pdfki compress Surat_Lamaran.pdf` and the `--size-max 200KB` and `--no-images` variants, and check that the sizes match the old script.
- `uv tool install --editable .`, then `which pdfki` and `pdfki compress …` from another directory. After `uv tool uninstall pdfki`, `which pdfki` finds nothing.
- `pdfki check` on the signed `signed_….pdf`: shows the signer and a VALID/INVALID status. Change one byte in a copy and it must report INVALID. Running it on an unsigned PDF prints "no digital signatures found" and exits with code 0.
- `pdfki check Surat_Lamaran.pdf`: the hash matches `sha256sum`, and the dates and page count match what `pdfinfo` reports.
