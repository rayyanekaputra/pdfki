"""Extraction engine: text and embedded files (attachments), with defanging.

PDFs from strangers are an expected input, so everything here treats the
file as hostile: attachment names are sanitised, nothing is ever executed,
risky files are renamed with a ``.dontrun`` suffix, and decoding is capped.
This module only computes and writes; the CLI does the printing.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf

DEFANG = ".dontrun"
MAX_ATTACHMENT = 512 * 1024**2  # refuse to decode past this (decompression bombs)
DEFAULT_DIR = Path("extracts")

# ---------------------------------------------------------------- classification

RISKY, NOTE, CLEAN = "risky", "note", "clean"

WIN_EXE = "Windows executable"
UNIX_EXE = "Unix executable"
MACHO = "Mach-O executable"
SCRIPT = "script"
SHORTCUT = "shortcut/launcher"
JAVA = "Java/Android package"
MACRO = "Office document with macros"
OLE = "legacy Office file (may hold macros)"
ARCHIVE = "archive"
DISK = "disk image"
PDF = "PDF (run pdfki check/extract on it too)"
HTML, SVG, XML, RTF = "HTML", "SVG", "XML", "RTF"
UNKNOWN = "unknown type"
TEXT, OFFICE, FONT, MEDIA = "text", "Office document", "font", "audio/video"
JPEG, PNG, GIF, WEBP, BMP, TIFF = "JPEG image", "PNG image", "GIF image", "WebP image", "BMP image", "TIFF image"

RISKY_KINDS = {WIN_EXE, UNIX_EXE, MACHO, SCRIPT, SHORTCUT, JAVA, MACRO, OLE, ARCHIVE, DISK, PDF}
NOTE_KINDS = {HTML, SVG, XML, RTF}
# Content kinds precise enough that a contradicting extension is suspicious.
BINARY_KINDS = RISKY_KINDS | {JPEG, PNG, GIF, WEBP, BMP, TIFF, FONT, MEDIA, OFFICE, RTF}


def _exts(kind: str, names: str) -> dict[str, str]:
    return {"." + e: kind for e in names.split()}


EXT_KIND: dict[str, str] = {
    **_exts(WIN_EXE, "exe dll scr com msi cpl sys pif"),
    **_exts(UNIX_EXE, "elf so"),
    **_exts(MACHO, "dylib app"),
    **_exts(SCRIPT, "bat cmd ps1 psm1 vbs vbe js jse wsf wsh hta sh bash py pl rb applescript command"),
    **_exts(SHORTCUT, "lnk url scf desktop inf reg"),
    **_exts(JAVA, "jar apk class jnlp"),
    **_exts(MACRO, "docm xlsm pptm dotm xltm xlam ppam"),
    **_exts(OLE, "doc xls ppt msg"),
    **_exts(ARCHIVE, "zip rar 7z gz tgz bz2 xz tar cab"),
    **_exts(DISK, "iso img vhd vhdx dmg"),
    **_exts(PDF, "pdf"),
    **_exts(HTML, "html htm xhtml mht"),
    **_exts(SVG, "svg"),
    **_exts(XML, "xml"),
    **_exts(RTF, "rtf"),
    **_exts(TEXT, "txt csv tsv md json log ini cfg yaml yml"),
    **_exts(OFFICE, "docx xlsx pptx odt ods odp epub"),
    **_exts(JPEG, "jpg jpeg jpe jfif"),
    **_exts(PNG, "png"),
    **_exts(GIF, "gif"),
    **_exts(WEBP, "webp"),
    **_exts(BMP, "bmp"),
    **_exts(TIFF, "tif tiff"),
    **_exts(FONT, "ttf otf woff woff2 ttc"),
    **_exts(MEDIA, "mp3 mp4 m4a mov wav avi ogg flac mkv webm"),
}

# (offset, magic, kind). PE, zip and text are handled in code.
SIGNATURES: list[tuple[int, bytes, str]] = [
    (0, b"\x7fELF", UNIX_EXE),
    (0, b"\xfe\xed\xfa\xce", MACHO), (0, b"\xfe\xed\xfa\xcf", MACHO),
    (0, b"\xce\xfa\xed\xfe", MACHO), (0, b"\xcf\xfa\xed\xfe", MACHO),
    (0, b"\xca\xfe\xba\xbe", JAVA),  # Java .class, or a fat Mach-O: risky either way
    (0, b"#!", SCRIPT),
    (0, b"L\x00\x00\x00\x01\x14\x02\x00", SHORTCUT),
    (0, b"PK\x05\x06", ARCHIVE),
    (0, b"Rar!\x1a\x07", ARCHIVE), (0, b"7z\xbc\xaf\x27\x1c", ARCHIVE),
    (0, b"\x1f\x8b", ARCHIVE), (0, b"BZh", ARCHIVE), (0, b"\xfd7zXZ\x00", ARCHIVE),
    (0, b"MSCF\x00\x00\x00\x00", ARCHIVE), (257, b"ustar", ARCHIVE),
    (32769, b"CD001", DISK), (34817, b"CD001", DISK), (36865, b"CD001", DISK),
    (0, b"conectix", DISK), (0, b"vhdxfile", DISK),
    (0, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", OLE),
    (0, b"{\\rtf", RTF),
    (0, b"\xff\xd8\xff", JPEG), (0, b"\x89PNG\r\n\x1a\n", PNG),
    (0, b"GIF87a", GIF), (0, b"GIF89a", GIF),
    (0, b"II*\x00", TIFF), (0, b"MM\x00*", TIFF),
    (0, b"\x00\x01\x00\x00\x00", FONT), (0, b"OTTO", FONT), (0, b"wOFF", FONT),
    (0, b"wOF2", FONT), (0, b"ttcf", FONT),
    (0, b"ID3", MEDIA), (4, b"ftyp", MEDIA), (0, b"OggS", MEDIA), (0, b"fLaC", MEDIA),
    (0, b"\x1aE\xdf\xa3", MEDIA),
]


def _pe_at(data: bytes, off: int) -> bool:
    """True if a real PE executable header starts at ``off`` (``MZ`` ... ``PE\\0\\0``)."""
    if data[off:off + 2] != b"MZ" or len(data) < off + 0x40:
        return False
    lfanew = int.from_bytes(data[off + 0x3C:off + 0x40], "little")
    return 0x40 <= lfanew <= 0x1000 and data[off + lfanew:off + lfanew + 4] == b"PE\x00\x00"


def _elf_at(data: bytes, off: int) -> bool:
    h = data[off:off + 7]
    return len(h) == 7 and h[:4] == b"\x7fELF" and h[4] in (1, 2) and h[5] in (1, 2) and h[6] == 1


def _zip_kind(data: bytes) -> str:
    """Look only at a zip's listing (nothing is extracted) to tell what it is."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = z.namelist()
    except Exception:  # noqa: BLE001  (broken zip: still an archive)
        return ARCHIVE
    low = [n.lower() for n in names]
    if any(n.endswith("vbaproject.bin") for n in low):
        return MACRO
    if "meta-inf/manifest.mf" in low or "classes.dex" in low or "androidmanifest.xml" in low:
        return JAVA
    if "[content_types].xml" in low or "mimetype" in low:
        return OFFICE
    return ARCHIVE


def _text_kind(data: bytes) -> str | None:
    head = data[:4096]
    if b"\x00" in head:
        return None
    try:
        text = head.decode("utf-8")
    except UnicodeDecodeError as e:
        if e.start < len(head) - 4:  # a cut multi-byte char at the end is fine
            return None
        text = head[:e.start].decode("utf-8")
    t = text.lstrip("\ufeff \t\r\n").lower()
    if t.startswith(("<!doctype html", "<html")):
        return HTML
    if t.startswith("<svg") or (t.startswith("<?xml") and "<svg" in t[:1024]):
        return SVG
    if t.startswith("<?xml"):
        return XML
    return TEXT


def sniff(data: bytes) -> str | None:
    """What the bytes really are, from magic numbers. ``None`` if unknown binary."""
    if _pe_at(data, 0):
        return WIN_EXE
    if data[:4] == b"PK\x03\x04":
        return _zip_kind(data)
    if b"%PDF" in data[:1024]:
        return PDF
    if data[:2] == b"BM" and len(data) > 10 and data[6:10] == b"\x00\x00\x00\x00":
        return BMP
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return WEBP
    if data[:4] == b"RIFF" and data[8:12] in (b"WAVE", b"AVI "):
        return MEDIA
    if len(data) >= 512 and data[-512:-508] == b"koly":
        return DISK
    for off, magic, kind in SIGNATURES:
        if data[off:off + len(magic)] == magic:
            return kind
    return _text_kind(data)


def hidden_executable(data: bytes) -> int | None:
    """Offset (> 0) of a real PE or ELF header buried inside the data, binwalk-style."""
    for magic, check in ((b"MZ", _pe_at), (b"\x7fELF", _elf_at)):
        off = data.find(magic, 1)
        while off != -1:
            if check(data, off):
                return off
            off = data.find(magic, off + 1)
    return None


@dataclass
class Verdict:
    kind: str
    level: str  # RISKY, NOTE or CLEAN
    reason: str


def classify(name: str, data: bytes) -> Verdict:
    ext = os.path.splitext(name)[1].lower()
    named = EXT_KIND.get(ext)
    real = sniff(data)

    if real in RISKY_KINDS:
        if named and named != real:
            return Verdict(real, RISKY, f"named {ext} but the content is: {real}")
        return Verdict(real, RISKY, real)
    if named in RISKY_KINDS:
        return Verdict(named, RISKY, named)
    off = hidden_executable(data)
    if off is not None:
        return Verdict(WIN_EXE if _pe_at(data, off) else UNIX_EXE, RISKY,
                       f"hidden executable at offset {off}")
    if real in BINARY_KINDS and named and named != real:
        return Verdict(real, RISKY, f"named {ext} but the content is: {real}")
    if real in NOTE_KINDS or named in NOTE_KINDS:
        k = real if real in NOTE_KINDS else named
        return Verdict(k, NOTE, "active content (scripts)" if k != RTF else "RTF (has an exploit history)")
    if real is None:
        return Verdict(UNKNOWN, NOTE, "unknown type")
    return Verdict(real, CLEAN, real)


# ---------------------------------------------------------------- names and paths

_BAD_CHARS = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
             *(f"LPT{i}" for i in range(1, 10))}


def safe_name(raw: str, taken: set[str], index: int, suffix: str = "") -> str:
    """A filename that can't escape the output folder, clash, or misbehave on Windows."""
    name = re.split(r"[/\\]", raw)[-1]
    name = _BAD_CHARS.sub("_", name).strip(" .")
    stem, ext = os.path.splitext(name)
    if stem.split(".")[0].upper() in _RESERVED:
        stem = "_" + stem
    if len(ext) > 20:
        stem, ext = stem + ext, ""
    stem = stem[: 200 - len(ext) - len(suffix)]
    if not stem:
        stem, ext = f"attachment-{index}", ext or ".bin"
    n = 1
    while True:
        cand = f"{stem}{'' if n == 1 else f'-{n}'}{ext}{suffix}"
        if cand.lower() not in taken:
            taken.add(cand.lower())
            return cand
        n += 1


def output_dir(src: Path, out: str | None) -> Path:
    """``extracts/<stem>/`` (or ``<out>/<stem>/``), numbered so nothing is reused."""
    base = Path(out) if out else DEFAULT_DIR
    d, n = base / src.stem, 1
    while d.exists() or d.is_symlink():
        n += 1
        d = base / f"{src.stem}-{n}"
    return d


def _write_new(path: Path, data: bytes) -> None:
    """Create a new file: never overwrite, never follow a symlink, never executable."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


# ---------------------------------------------------------------- attachments


class TooBig(Exception):
    pass


def _decode(stream: pikepdf.Stream) -> bytes:
    declared = stream.get("/Params", {}).get("/Size") if isinstance(stream.get("/Params"), pikepdf.Dictionary) else None
    if declared is not None and int(declared) > MAX_ATTACHMENT:
        raise TooBig
    filt = stream.get("/Filter")
    if isinstance(filt, pikepdf.Array) and len(filt) == 1:
        filt = filt[0]
    if filt == pikepdf.Name.FlateDecode and "/DecodeParms" not in stream:
        # Inflate with a ceiling so a tiny stream can't expand to gigabytes.
        import zlib
        out = zlib.decompressobj().decompress(stream.read_raw_bytes(), MAX_ATTACHMENT + 1)
    else:
        if len(stream.read_raw_bytes()) > MAX_ATTACHMENT:
            raise TooBig
        out = stream.read_bytes()
    if len(out) > MAX_ATTACHMENT:
        raise TooBig
    return out


@dataclass
class _Found:
    name: str
    stream: pikepdf.Stream
    source: str


def _from_filespec(fs, fallback: str) -> tuple[str, pikepdf.Stream] | None:
    if not isinstance(fs, pikepdf.Dictionary) or not isinstance(fs.get("/EF"), pikepdf.Dictionary):
        return None
    ef = fs.EF
    stream = ef.get("/UF") or ef.get("/F")
    if not isinstance(stream, pikepdf.Stream):
        return None
    name = fs.get("/UF") or fs.get("/F") or fallback
    return str(name), stream


def find_attachments(pdf: pikepdf.Pdf) -> list[_Found]:
    found: list[_Found] = []
    seen: set = set()

    def add(hit, source):
        if not hit:
            return
        name, stream = hit
        key = stream.objgen if stream.objgen != (0, 0) else id(stream)
        if key in seen:
            return
        seen.add(key)
        found.append(_Found(name, stream, source))

    names = pdf.Root.get("/Names")
    if isinstance(names, pikepdf.Dictionary) and "/EmbeddedFiles" in names:
        try:
            for key, fs in pikepdf.NameTree(names.EmbeddedFiles).items():
                add(_from_filespec(fs, str(key)), "embedded file")
        except Exception:  # noqa: BLE001  (malformed tree: keep what we have)
            pass
    for i, page in enumerate(pdf.pages, 1):
        annots = page.obj.get("/Annots")
        if not isinstance(annots, pikepdf.Array):
            continue
        for a in annots:
            if isinstance(a, pikepdf.Dictionary) and a.get("/Subtype") == pikepdf.Name.FileAttachment:
                add(_from_filespec(a.get("/FS"), f"page{i}-attachment"), f"page {i} annotation")
    return found


# ---------------------------------------------------------------- text


def extract_text(src: Path) -> tuple[list[str | None], int]:
    """Text per page (``None`` where a page failed) and the page count."""
    from pdfminer.converter import TextConverter
    from pdfminer.layout import LAParams
    from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
    from pdfminer.pdfpage import PDFPage

    pages: list[str | None] = []
    rsrc = PDFResourceManager()
    with open(src, "rb") as f:
        it = iter(PDFPage.get_pages(f))
        while True:
            try:
                page = next(it)
            except StopIteration:
                break
            except Exception:  # noqa: BLE001  (page tree broken past here)
                pages.append(None)
                break
            buf = io.StringIO()
            dev = TextConverter(rsrc, buf, laparams=LAParams())
            try:
                PDFPageInterpreter(rsrc, dev).process_page(page)
                pages.append(buf.getvalue())
            except Exception:  # noqa: BLE001
                pages.append(None)
            finally:
                dev.close()
    return pages, len(pages)


# ---------------------------------------------------------------- driver


@dataclass
class Attachment:
    raw_name: str
    saved_as: str | None
    size: int
    sha256: str
    source: str
    verdict: Verdict | None
    error: str = ""


@dataclass
class ExtractResult:
    src: Path
    outdir: Path | None = None
    pages: int = 0
    text_pages: int = 0
    empty_pages: list[int] = field(default_factory=list)
    failed_pages: list[int] = field(default_factory=list)
    text_file: Path | None = None
    text_size: int = 0
    attachments: list[Attachment] = field(default_factory=list)

    @property
    def risky(self) -> bool:
        return any(a.verdict and a.verdict.level == RISKY for a in self.attachments)


def extract(src: Path, out: str | None, text: bool, attachments: bool,
            dry_run: bool = False) -> ExtractResult:
    """Extract from one PDF. Raises on unreadable/encrypted input."""
    res = ExtractResult(src)
    with pikepdf.open(src) as pdf:  # empty password: opens owner-locked files
        res.pages = len(pdf.pages)
        payloads: list[tuple[Attachment, bytes | None]] = []
        if attachments:
            taken: set[str] = set()
            for i, f in enumerate(find_attachments(pdf), 1):
                try:
                    data = _decode(f.stream)
                except TooBig:
                    payloads.append((Attachment(f.name, None, 0, "", f.source, None,
                                                f"larger than {MAX_ATTACHMENT // 1024**2} MB, skipped"), None))
                    continue
                except Exception as e:  # noqa: BLE001
                    payloads.append((Attachment(f.name, None, 0, "", f.source, None,
                                                f"can't decode ({e})"), None))
                    continue
                v = classify(f.name, data)
                saved = safe_name(f.name, taken, i, DEFANG if v.level == RISKY else "")
                payloads.append((Attachment(f.name, saved, len(data),
                                            hashlib.sha256(data).hexdigest(), f.source, v), data))
        res.attachments = [a for a, _ in payloads]

    body = ""
    if text and not dry_run:
        pages, res.pages = extract_text(src)
        parts = []
        for n, t in enumerate(pages, 1):
            if t is None:
                res.failed_pages.append(n)
                t = ""
            elif not t.strip():
                res.empty_pages.append(n)
            else:
                res.text_pages += 1
            parts.append(f"--- page {n} ---\n{t.rstrip()}\n")
        if res.text_pages:
            body = "\n".join(parts)

    writable = [(a, d) for a, d in payloads if d is not None]
    if dry_run or (not body and not writable):
        return res

    res.outdir = output_dir(src, out)
    res.outdir.mkdir(parents=True)
    if body:
        res.text_file = res.outdir / f"{src.stem}.txt"
        data = body.encode("utf-8")
        _write_new(res.text_file, data)
        res.text_size = len(data)
    if writable:
        adir = res.outdir / "attachments"
        adir.mkdir()
        root = adir.resolve()
        for a, data in writable:
            path = adir / a.saved_as
            if path.resolve().parent != root:  # belt and braces; safe_name already ensures this
                a.error, a.saved_as = "unsafe name, skipped", None
                continue
            _write_new(path, data)
    return res
