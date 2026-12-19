# pdfki: `extract` command (text + attachments)

> **Status: final** (2026-12-19), all decisions made, waiting for GO. The previous plan (uv project, colourful help, `check`) is done and lives in git history.

## Context
You want to get things out of a PDF: its **text**, and any **files embedded in it**. Part of the reason is triage: PDFs sometimes carry hidden payloads (executables, scripts, macro documents) as attachments. Pulling them out *safely*, without opening them, so they can be inspected or hashed is a valid use case. The command is designed around that.

Scope grows from "compress + check" to "compress + check + extract". Nothing else.

## Command
```
pdfki extract berkas.pdf                 # text + attachments
pdfki extract berkas.pdf --text          # text only
pdfki extract berkas.pdf --attachments   # attachments only
pdfki extract berkas.pdf --list          # list attachments, write nothing
pdfki extract *.pdf                      # batch
pdfki extract berkas.pdf -o somewhere/   # output parent directory
```
- `--text` and `--attachments` can be combined. With neither, both are extracted.
- `--list` is a dry run: it shows each attachment's name, size, type and SHA-256 but writes nothing. It's useful for a quick look at a suspicious file.

## Output
```
extracts/                 # in the current directory (or -o DIR)
  berkas/
    berkas.txt            # text, with a "--- page N ---" separator between pages
    attachments/
      invoice.xlsx
      payload.exe.dontrun
  laporan/
    laporan.txt
```
- Default: `./extracts/`, created if missing. With `-o DIR`, DIR is used in place of `./extracts/`.
- One subfolder per PDF, named after the PDF's stem, so batches don't mix.
- **Never overwrite:** if `extracts/berkas/` exists, use `extracts/berkas-2/`, `-3`, and so on. This also covers two inputs with the same name from different folders.
- No subfolder is created when there is nothing to write (no text and no attachments). Report "nothing to extract".
- `*.pdfki.pdf` inputs are not skipped. Unlike `compress`, extracting from a pdfki output is fine.

## Report (stdout)
```
ok    berkas.pdf -> extracts/berkas/
      text         12/14 pages, 18.2 KB  -> berkas.txt
                   WARNING: pages 3, 9 have no text (scanned? OCR not supported yet)
      attachments  2 found
        invoice.xlsx          41.0 KB  sha256 3f9a…  (embedded file)
        payload.exe.dontrun   96.5 KB  sha256 c01d…  (page 2 annotation)  RISKY: Windows executable
        page.html             2.1 KB   sha256 77b0…  (embedded file)      note: active content (scripts)
      WARNING: risky files found (e.g. .exe). Don't run them. They were renamed with a .dontrun suffix.
```
- Short hash in the normal output, full hash in `--list` (it can be pasted into VirusTotal and similar services).
- `RISKY` and `note` labels come from the classification in **Defang rules** below.
- The final line is a total when there are several files.

## Defang rules
Each attachment is classified from **both** its name (extension) and its content (magic bytes, plus two cheap deeper checks). Content wins when the two disagree. The first matching rule applies.

### RISKY: defanged (saved as `<name>.dontrun`)
| # | Category | Detected by |
|---|---|---|
| 1 | **Windows executable**: `.exe .dll .scr .com .msi .cpl .sys .pif` | extension, or `MZ` at 0 with a valid `PE\0\0` header at the `e_lfanew` offset |
| 2 | **Unix/Mac executable**: ELF, Mach-O, `.so .dylib .app .elf .bin`(only if magic matches) | extension, or `\x7fELF`, `\xfe\xed\xfa\xce/\xcf`, `\xce/\xcf\xfa\xed\xfe`, `\xca\xfe\xba\xbe` (fat Mach-O; `.class` shares it, so both count as RISKY) |
| 3 | **Script**: `.bat .cmd .ps1 .psm1 .vbs .vbe .js .jse .wsf .wsh .hta .sh .bash .py .pl .rb .applescript .command` | extension, or a `#!` start |
| 4 | **Shortcut/launcher**: `.lnk .url .scf .desktop .inf .reg` | extension, or `.lnk` magic `4C 00 00 00 01 14 02 00` |
| 5 | **Java/Android**: `.jar .apk .class .jnlp` | extension, or zip holding `META-INF/MANIFEST.MF` or `classes.dex` |
| 6 | **Macro Office**: `.docm .xlsm .pptm .dotm .xltm .xlam .ppam`; a zip-Office file holding `vbaProject.bin`; legacy OLE (`D0 CF 11 E0`: `.doc .xls .ppt .msg`) | extension, zip listing, or OLE magic (OLE isn't parsed for macros, so every OLE file counts as RISKY) |
| 7 | **Archive/disk image**: `.zip .rar .7z .gz .tgz .bz2 .xz .tar .cab .iso .img .vhd .vhdx .dmg` | extension, or `PK\x03\x04` (when not a recognised clean docx/xlsx/pptx), `Rar!`, `7z\xbc\xaf`, `\x1f\x8b`, `BZh`, `\xfd7zXZ`, `ustar` at 257, `MSCF`, `CD001` at 32769, `conectix`/`koly`. **Never unpacked.** |
| 8 | **Nested PDF** | `%PDF` within the first 1024 bytes. Hint: "run `pdfki check`/`pdfki extract` on it". |
| 9 | **Name/content mismatch**: the content is a *known* type that contradicts the extension (e.g. `foto.jpg` = `MZ`) | magic ≠ the extension's expected family. The reason shows both: "RISKY: named .jpg but is a Windows executable". |
| 10 | **Hidden executable**: a valid `MZ`+PE or `\x7fELF` header found at any offset > 0 | binwalk-style `bytes.find` scan over the whole attachment (bounded by the 512 MB cap). Each `MZ` hit is checked for a PE header, so random "MZ" bytes don't cause false alarms. The reason shows the offset. |

### Note: warned, not renamed
| Category | Why |
|---|---|
| `.html .htm .xhtml .svg .xml .mht` (or `<html`, `<svg`, `<?xml` at the start, after any whitespace) | can carry scripts or phishing forms, but browsers sandbox them |
| `.rtf` (`{\rtf`) | an exploit history, but an ordinary document format |
| Unknown binary (no known magic and not plain text) | "unknown type", with the SHA-256 shown for lookup |

### Clean: written as is
Plain text, CSV, images (JPEG/PNG/GIF/WebP/BMP/TIFF), fonts, audio/video, and `.docx/.xlsx/.pptx/.odt` with no macros, as long as the **content matches the name**. A clean Office file is a zip whose listing has `[Content_Types].xml` (or `mimetype` for ODF) and no `vbaProject.bin`.

### Implementation notes
- The zip checks use stdlib `zipfile` on an in-memory `BytesIO`. They read only the **listing**, never extract anything, and a broken zip just stays classified as an archive.
- One table in `extract.py`: `SIGNATURES = [(offset, magic, kind)]`, plus `EXT_KIND = {ext: kind}` and `RISKY_KINDS`/`NOTE_KINDS` sets. `classify(name, data) -> Verdict(kind, level, reason)`, where level is `clean`, `note` or `risky`.
- An extension that's already `.dontrun` is still renamed (`x.dontrun.dontrun`). Harmless, and it keeps the rule simple.

## Safety (malicious PDFs are an expected input)
1. **Filenames are untrusted.** Keep only the base name. Strip path separators, `..`, NUL and control characters, plus Windows-reserved names and characters (ready for later Windows support). Trim to 200 characters, and fall back to `attachment-N.bin` when nothing is left. As a final guard, assert that the resolved output path is inside `attachments/`.
2. **Duplicate names** get `name-2.ext` and so on. Never overwrite.
3. **Never execute or open anything.** Files are written with mode `0o600` (no exec bit), using exclusive create (`open(..., "xb")`) so a pre-existing symlink can't redirect the write.
4. **Size cap:** stop decoding an attachment past 512 MB and report it. This guards against decompression bombs, where a tiny compressed stream inflates to gigabytes.
5. **Text extraction is bounded too:** catch per-page errors, so a malformed page is reported and skipped and doesn't kill the whole run.
6. The help text and the RISKY warning say clearly: *don't open extracted files you don't trust; scan them first*.
7. **Defang:** every RISKY attachment (see Defang rules) is saved with `.dontrun` appended (`payload.exe` → `payload.exe.dontrun`), so it can't be launched by a double-click or by its extension. The report shows the on-disk name. When at least one file was defanged, print a closing warning (yellow, bold):
   `WARNING: risky files found (e.g. .exe). Don't run them. They were renamed with a .dontrun suffix.`
   `--list` shows the same RISKY flag and warning but renames nothing, since it writes nothing.

## Implementation

### Dependencies
- `uv add pdfminer.six`: text extraction (MIT, good reading order and spacing). Imported lazily in `cmd_extract`.
- Attachments and file-type sniffing use pikepdf and a small built-in magic-bytes table. No extra dependency.

### New module `src/pdfki/extract.py` (engine, no printing, like `check.py`)
- `extract_text(path) -> list[str | None]`: one entry per page, `None` for a page that errored. Uses `pdfminer.high_level.extract_pages` with default `LAParams`, so pages can be counted and empty ones found.
- `find_attachments(pdf) -> list[Attachment]`: `Attachment(name, data_getter, size, source, page)`. Sources:
  - the document-level `/Names /EmbeddedFiles` tree (via `pdf.attachments`);
  - page `/Annots` with `/Subtype /FileAttachment` (via each annotation's `/FS` `/EF`).
  - Prefer `/UF` over `/F` for the name. Deduplicate when the same stream appears in both places.
- `safe_name(raw, taken) -> str` and `classify(name, data) -> Verdict` (see Defang rules).
- `output_dir(src, out) -> Path`: `extracts/<stem>/` (or `<out>/<stem>/`) with `-N` numbering.
- `extract(src, out, text, attachments, dry_run) -> ExtractResult`: a dataclass the CLI prints, and one a future GUI or `--json` can reuse.

### `cli.py`
- `cmd_extract` plus an `extract` subparser with grouped options:
  - what: `--text`, `--attachments`;
  - output: `-o`, `--list`;
  - examples, and notes on the safety rules and the folder layout.
- Exit code 1 if any file was unreadable, else 0. RISKY files don't change the exit code (they're a warning, not a failure).
- Password-locked PDFs: try opening with an empty password (common for "owner-locked" files). If that fails, report "encrypted, password required" and continue the batch. A `--password` option is deferred.
- Top-level help: add `extract` with its option summary and two examples.

### Docs
- AGENTS.md: scope, a new `extract` section with the decisions above, the layout (`extract.py`) and the open items (OCR, `--password`, image extraction later).

## Verification (scratchpad test PDFs, built with pikepdf + reportlab-free raw content)
1. Text PDF: the extracted text matches, and the page separators and counts are right.
2. PDF with one blank page and one image-only page: both are reported as no-text pages.
3. Attachments: a PDF with an embedded `notes.txt` plus a page annotation holding a fake `MZ…` file named `foto.jpg`. Both are extracted with byte-for-byte matching SHA-256, and `foto.jpg` is flagged RISKY (name/content mismatch), saved as `foto.jpg.dontrun`, and the closing warning is printed. A clean PDF prints no warning.
4. **Defang table:** one generated attachment per rule. A real-ish PE stub (`MZ` + `PE\0\0` at `e_lfanew`), ELF, `#!/bin/sh`, `.lnk` magic, a zip with `META-INF/MANIFEST.MF`, a `.docx` with `vbaProject.bin`, an OLE header, a plain zip, `%PDF`, a JPEG with a PE appended at offset 5000, `.html`, `.rtf`, and a clean `.docx`, `.png` and `.txt`. Each one gets the expected level, and only the RISKY ones end in `.dontrun`. Negative case: random bytes containing `MZ` with no PE header are **not** flagged.
5. **Hostile names:** attachments named `../../evil.sh`, `/etc/passwd`, `CON.txt`, `a\x00b` and an empty name. All land inside `attachments/` with sanitised names. A duplicate name gets `-2`.
6. `extracts/berkas/` already exists, so the run writes `extracts/berkas-2/`; two inputs `a/x.pdf` and `b/x.pdf` give `x/` and `x-2/`. `--list` writes nothing.
7. Written files have no exec bit (`stat`).
8. A corrupt PDF gives exit code 1 and the batch continues. An encrypted PDF gives a clean error.
9. `uv run pdfki`, `pdfki extract --help` and `pdfki extract x.pdf | cat`: help and colours are correct, and piped output is plain.

## Commits
1. `Add pdfminer.six dependency` together with the `extract.py` engine.
2. `Add pdfki extract command` (CLI + help).
3. `Document extract in AGENTS.md`.

## Decisions
- Output goes to `./extracts/<stem>/`, with `-N` numbering. Never overwrite.
- RISKY files get a `.dontrun` suffix and a closing warning. Archives are defanged too, since they're the most common delivery vehicle. HTML/SVG/RTF get a note only.
- Text extraction uses pdfminer.six.
- Deferred: OCR, `--password`, image extraction, unpacking archives, parsing OLE files for macros.
