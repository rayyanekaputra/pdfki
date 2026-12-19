# pdfki

> **note: this is still wip.** it works but flags and output might change.

a small pdf toolkit for the terminal. compress pdfs, inspect them, extract stuff from them.

### about the project

pdfki is pdf-ki, part of my linuxki series. "ki" is an imbuhan in the makassar dialect that means "to do", like logski means "to log it". so pdfki is "to pdf it".

## what it does

- **compress**: makes pdfs smaller by shrinking images and cleaning up the file structure. if the result ends up bigger you get the original back.
- **check**: reports whats inside a pdf. hashes, metadata, encryption, pages, fonts, attachments, javascript, and whether the digital signatures are valid.
- **extract**: pulls out the text and any embedded files. risky files (exes, scripts, macro docs, archives, a jpg thats actually an exe, etc) get a `.dontrun` suffix so they cant be opened by accident.

it never overwrites the input. output always goes to a new file or folder.

## install

needs [uv](https://docs.astral.sh/uv/).

```sh
uv tool install --editable .   # from the repo, puts pdfki on your PATH (~/.local/bin)
uv tool uninstall pdfki        # remove it
```

## usage

```sh
pdfki                                    # lists all commands with examples
```

### compress

```sh
pdfki compress berkas.pdf                # -> berkas.pdfki.pdf
pdfki compress berkas.pdf -q 60          # quality 1-100, "60%" also works
pdfki compress berkas.pdf --size-max 1MB # picks the quality to fit under 1MB
pdfki compress berkas.pdf --no-images    # leave images alone, only clean up structure
pdfki compress *.pdf -o out/             # batch
```

### check

```sh
pdfki check berkas.pdf                   # full report
pdfki check *.pdf                        # batch
pdfki check berkas.pdf --trust root.crt  # also trust this root certificate
```

signatures are checked offline in two parts: integrity (was the file changed after signing) and identity (is the signer trusted). a lot of local CAs like the indonesian ones arent in the default trust list, so untrusted shows as a warning and not a failure.

### extract

```sh
pdfki extract berkas.pdf                 # text + attachments -> extracts/berkas/
pdfki extract berkas.pdf --text          # text only
pdfki extract berkas.pdf --attachments   # attachments only
pdfki extract suspicious.pdf --list      # list attachments, writes nothing
```

output:

```
extracts/
  berkas/
    berkas.txt
    attachments/
      invoice.xlsx
      payload.exe.dontrun
```

files are identified by their content (magic bytes), not just the name, so a renamed exe still gets caught. each attachment gets a sha256 you can look up on virustotal. dont run files you extracted from a pdf you dont trust.

## dev

```sh
uv run pdfki compress berkas.pdf         # uv manages the .venv
uv add <package>                         # add a dependency
```

built with python, [pikepdf](https://github.com/pikepdf/pikepdf), [pillow](https://python-pillow.org/), [pyhanko](https://github.com/MatthiasValvekens/pyHanko) and [pdfminer.six](https://github.com/pdfminer/pdfminer.six).

## next

- gui
- windows support
- maybe ocr, merge, split later
