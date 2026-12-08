# AGENTS.md

Guidance for AI coding agents working on **pdfki**.

## Project

pdfki is a personal PDF toolkit, built as a CLI. The long-term goal is a full suite of PDF tools (merge, split, OCR, and so on). The **current scope is compression only**. Don't add other features unless asked.

## Status

Early planning. The stack isn't decided yet (the leading option is Python with pikepdf and Pillow). Ask before you commit to one.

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
- A single executable file, `pdfki`, with the shebang `#!/usr/bin/env -S uv run --script` and PEP 723 inline dependencies (pikepdf, pillow).
- Skip images that are tiny, 1-bit or masks. Only replace an image when the new version is smaller.
- `--size-max` binary-searches the quality from 5 to 95.

## Principles

- **CLI first.** No GUI or web UI for now.
- **Never make a file worse.** If the compressed output is larger than the input, keep the original.
- **Never overwrite the input by default.** Write to a new file unless the user asks otherwise.
- **Report results.** Show the size before and after, and the percentage saved.
- **Build for the suite.** Structure the code so more commands (subcommands) can be added later, but don't build them ahead of time.

## Working style

- The owner often works in "discussion mode". When they say so, talk the idea through and don't write code.
- Keep changes small and focused.
- Update this file when decisions are made (stack, commands, layout).
