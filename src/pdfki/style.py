"""Tiny ANSI colour helpers and a colourful argparse help formatter.

Colour is used only when the stream is a terminal, NO_COLOR is unset and
TERM isn't "dumb". FORCE_COLOR turns it on regardless.
"""

from __future__ import annotations

import argparse
import os
import re
import sys


def _enabled(stream=sys.stdout) -> bool:
    if os.environ.get("FORCE_COLOR"):
        return True
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return False
    return hasattr(stream, "isatty") and stream.isatty()


COLOR = _enabled()
COLOR_ERR = _enabled(sys.stderr)


def _sgr(*codes: int):
    def wrap(text: object, err: bool = False) -> str:
        on = COLOR_ERR if err else COLOR
        if not on:
            return str(text)
        return f"\033[{';'.join(map(str, codes))}m{text}\033[0m"
    return wrap


bold = _sgr(1)
dim = _sgr(2)
red = _sgr(31)
green = _sgr(32)
yellow = _sgr(33)
blue = _sgr(34)
magenta = _sgr(35)
cyan = _sgr(36)
bold_red = _sgr(1, 31)
bold_green = _sgr(1, 32)
bold_yellow = _sgr(1, 33)
bold_cyan = _sgr(1, 36)


def heading(text: str) -> str:
    return bold_yellow(text)


def cmd(text: str) -> str:
    """An example command line, with any trailing '# comment' dimmed."""
    code, sep, comment = text.partition("#")
    if not sep:
        return bold(code)
    return bold(code) + dim(sep + comment)


_ANSI = re.compile(r"\033\[[0-9;]*m")
_FLAG = re.compile(r"(?<![\w-])(--?[A-Za-z][\w-]*)")


def visible_len(s: str) -> int:
    return len(_ANSI.sub("", s))


def _colour_option_line(line: str) -> str:
    # "  -q, --quality N     help text (default: 75)"
    m = re.match(r"(\s+)(\S.*?)(\s{2,}.*)?$", line)
    if not m:
        return line
    indent, inv, rest = m.group(1), m.group(2), m.group(3) or ""
    inv = _FLAG.sub(lambda f: bold_cyan(f.group(1)), inv)
    inv = re.sub(r"(?<=\s)([A-Z][A-Z_]*)\b", lambda v: magenta(v.group(1)), inv)
    rest = re.sub(r"\(default: [^)]*\)", lambda d: dim(d.group(0)), rest)
    return indent + inv + rest


class Formatter(argparse.RawDescriptionHelpFormatter):
    """RawDescription formatter; colours the finished text so alignment stays right."""

    def __init__(self, prog: str) -> None:
        super().__init__(prog, max_help_position=30, width=88)

    def format_help(self) -> str:
        text = super().format_help()
        if not COLOR:
            return text
        out, section = [], ""
        for line in text.split("\n"):
            if line.startswith("usage:"):
                line = heading("usage:") + line[6:]
            elif re.fullmatch(r"[^\s].*:", line):
                section = line
                line = heading(line)
            elif re.match(r"\s+-{1,2}[A-Za-z]", line):
                line = _colour_option_line(line)
            elif section == "commands:" and re.match(r"\s{2,}[a-z]", line):
                line = re.sub(r"^(\s+)(\S+)", lambda m: m.group(1) + bold_green(m.group(2)), line)
            elif section in ("positional arguments:",) and re.match(r"\s{2}[A-Z]", line):
                line = re.sub(r"^(\s+)(\S+)", lambda m: m.group(1) + magenta(m.group(2)), line)
            out.append(line)
        return "\n".join(out)
