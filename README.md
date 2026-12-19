# pdfki

> **heads up: this is still a work in progress.** things work, but flags and output might change. don't build anything serious on top of it yet.

a small pdf toolkit for the terminal. shrink pdfs, see what's inside them, and pull stuff out of them.

### wait, what's "pdfki"?

it's pdf-ki, part of my **linuxki** series. "ki" is an *imbuhan* (a suffix) in the makassar dialect that kind of means "go do it". like how i've got `logski`, which means "go log it". so pdfki is basically "go pdf it".

## what it does

- **compress**: makes pdfs smaller (shrinks images and cleans up the file's insides). it never makes a file worse: if the result would be bigger, you get the original back.
- **check**: tells you everything about a pdf: hashes, metadata, encryption, pages, fonts, attachments, javascript, and whether the digital signatures are legit.
- **extract**: pulls out the text and any files hidden inside the pdf. anything sketchy (exes, scripts, macro docs, archives, a "jpg" that's actually an exe...) gets renamed to `.dontrun` so you don't open it by accident.

it never overwrites your input. results always go to a new file or folder.

## install

you need [uv](https://docs.astral.sh/uv/).

```sh
uv tool install --editable .   # from the repo, puts `pdfki` on your PATH (~/.local/bin)
uv tool uninstall pdfki        # changed your mind
```

## usage

```sh
pdfki                                    # shows all commands and examples
```

### compress

```sh
pdfki compress berkas.pdf                # -> berkas.pdfki.pdf
pdfki compress berkas.pdf -q 60          # pick a quality (1-100, "60%" works too)
pdfki compress berkas.pdf --size-max 1MB # "just make it fit under 1MB"
pdfki compress berkas.pdf --no-images    # don't touch images, only clean up structure
pdfki compress *.pdf -o out/             # a whole bunch at once
```

### check

```sh
pdfki check berkas.pdf                   # the full report
pdfki check *.pdf                        # batch
pdfki check berkas.pdf --trust root.crt  # also trust this root certificate
```

signatures are checked offline in two parts. **integrity** asks whether the file was changed after it was signed. **identity** asks whether the signer is trusted. a lot of local CAs (like indonesian ones) aren't in the default trust list, so "untrusted" shows up yellow instead of as a failure.

### extract

```sh
pdfki extract berkas.pdf                 # text + attachments -> extracts/berkas/
pdfki extract berkas.pdf --text          # just the text
pdfki extract berkas.pdf --attachments   # just the attachments
pdfki extract suspicious.pdf --list      # peek first, writes nothing
```

you get this:

```
extracts/
  berkas/
    berkas.txt
    attachments/
      invoice.xlsx
      payload.exe.dontrun
```

files are identified by their actual content (magic bytes), not just their name, so a renamed exe won't sneak past. every attachment gets a sha256 you can look up on virustotal. still, **don't run stuff you pulled out of a random pdf.**

## dev stuff

```sh
uv run pdfki compress berkas.pdf         # uv handles the .venv for you
uv add <package>                         # add a dependency
```

built with python, [pikepdf](https://github.com/pikepdf/pikepdf), [pillow](https://python-pillow.org/), [pyhanko](https://github.com/MatthiasValvekens/pyHanko) and [pdfminer.six](https://github.com/pdfminer/pdfminer.six).

## what's next

- a gui
- windows support
- maybe ocr, merge, split... eventually
