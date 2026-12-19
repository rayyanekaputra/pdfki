"""Helpers shared by pdfki commands."""

from __future__ import annotations

import argparse
import glob
import re
import sys
from pathlib import Path

def parse_quality(text: str) -> int:
    m = re.fullmatch(r"\s*(\d{1,3})\s*%?\s*", text)
    if not m or not 1 <= int(m.group(1)) <= 100:
        raise argparse.ArgumentTypeError(f"invalid quality {text!r} (use 1-100, e.g. 80 or 80%)")
    return int(m.group(1))


_UNITS = {"": 1, "B": 1, "K": 1024, "KB": 1024, "M": 1024**2, "MB": 1024**2, "G": 1024**3, "GB": 1024**3}


def parse_size(text: str) -> int:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([KMG]?B?)\s*", text.upper())
    if not m:
        raise argparse.ArgumentTypeError(f"invalid size {text!r} (e.g. 1MB, 500KB)")
    return int(float(m.group(1)) * _UNITS[m.group(2)])


def human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return str(n)



def expand_inputs(patterns: list[str]) -> list[Path]:
    files: list[Path] = []
    for p in patterns:
        matches = [p] if Path(p).exists() else sorted(glob.glob(p))
        if not matches:
            print(f"pdfki: no such file: {p}", file=sys.stderr)
        files.extend(Path(m) for m in matches)
    seen, unique = set(), []
    for f in files:
        if f.resolve() not in seen:
            seen.add(f.resolve())
            unique.append(f)
    return unique

