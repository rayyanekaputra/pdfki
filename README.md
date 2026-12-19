# pdfki

A personal PDF toolkit for the command line.

## Install

Requires [uv](https://docs.astral.sh/uv/).

```sh
uv tool install --editable .   # from the repo; puts `pdfki` on your PATH (~/.local/bin)
uv tool uninstall pdfki        # remove it again
```

## Use

```sh
pdfki                                  # overview of commands
pdfki compress berkas.pdf --size-max 1MB
```

## Develop

```sh
uv run pdfki compress berkas.pdf       # uv manages .venv for you
uv add <package>                       # add a dependency
```
