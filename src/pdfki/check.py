"""The check command's engine: a read-only report on what's inside a PDF.

`inspect(path)` returns a Report: sections of (label, value, tone) rows, so
the same data can later feed a GUI or JSON output. Tones: "", "good",
"warn", "bad", "dim".
"""

from __future__ import annotations

import hashlib
import logging
import re
import warnings
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pikepdf

from .common import human

Row = tuple[str, str, str]


@dataclass
class Section:
    title: str
    rows: list[Row] = field(default_factory=list)

    def add(self, label: str, value: object, tone: str = "") -> None:
        self.rows.append((label, str(value), tone))


@dataclass
class Report:
    path: Path
    sections: list[Section] = field(default_factory=list)
    invalid_signature: bool = False
    unreadable: bool = False

    def section(self, title: str) -> Section:
        s = Section(title)
        self.sections.append(s)
        return s


# ---------------------------------------------------------------- helpers

_PDF_DATE = re.compile(
    r"D?:?(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?\s*([Zz+\-])?\s*(\d{2})?'?(\d{2})?'?"
)


def parse_pdf_date(text: str) -> datetime | None:
    """Parse a PDF date string like D:20261219084851+07'00'."""
    m = _PDF_DATE.match(str(text).strip())
    if not m:
        return None
    y, mo, d, h, mi, s, sign, tzh, tzm = m.groups()
    try:
        dt = datetime(int(y), int(mo or 1), int(d or 1), int(h or 0), int(mi or 0), int(s or 0))
    except ValueError:
        return None
    if sign in ("Z", "z"):
        return dt.replace(tzinfo=timezone.utc)
    if sign in ("+", "-"):
        off = timedelta(hours=int(tzh or 0), minutes=int(tzm or 0))
        return dt.replace(tzinfo=timezone(off if sign == "+" else -off))
    return dt


def fmt_date(dt: datetime | None, raw: object = None) -> str:
    if dt is None:
        return str(raw) if raw is not None else "-"
    out = dt.strftime("%Y-%m-%d %H:%M:%S")
    if dt.tzinfo is not None:
        off = dt.utcoffset() or timedelta(0)
        mins = int(off.total_seconds() // 60)
        out += f" UTC{'+' if mins >= 0 else '-'}{abs(mins) // 60:02d}:{abs(mins) % 60:02d}"
    return out


_PAPER = {"A3": (297, 420), "A4": (210, 297), "A5": (148, 210), "B5": (176, 250),
          "Letter": (215.9, 279.4), "Legal": (215.9, 355.6), "F4": (215, 330)}


def paper_name(w_mm: float, h_mm: float) -> str:
    a, b = sorted((w_mm, h_mm))
    for name, (pw, ph) in _PAPER.items():
        if abs(a - pw) <= 2 and abs(b - ph) <= 2:
            return name + (" landscape" if w_mm > h_mm else "")
    return f"{w_mm:.0f}x{h_mm:.0f} mm"


def _s(obj: object) -> str:
    try:
        return str(obj)
    except Exception:  # noqa: BLE001
        return repr(obj)


# ---------------------------------------------------------------- sections


def _file_section(rep: Report, data: bytes) -> None:
    sec = rep.section("File")
    sec.add("path", rep.path)
    sec.add("size", f"{human(len(data))} ({len(data):,} bytes)")
    sec.add("SHA-256", hashlib.sha256(data).hexdigest())
    sec.add("MD5", hashlib.md5(data).hexdigest(), "dim")  # noqa: S324 (identification only)


def _metadata_section(rep: Report, pdf: pikepdf.Pdf) -> None:
    sec = rep.section("Metadata")
    info = pdf.docinfo
    for key, label in (("/Title", "title"), ("/Author", "author"), ("/Subject", "subject"),
                       ("/Keywords", "keywords"), ("/Creator", "creator app"), ("/Producer", "producer")):
        if key in info and _s(info[key]).strip():
            sec.add(label, _s(info[key]).strip())
    created = modified = None
    for key, label in (("/CreationDate", "created"), ("/ModDate", "modified")):
        if key in info:
            dt = parse_pdf_date(_s(info[key]))
            sec.add(label, fmt_date(dt, info[key]))
            if key == "/CreationDate":
                created = dt
            else:
                modified = dt
    if created and modified and modified.replace(tzinfo=None) > created.replace(tzinfo=None) + timedelta(minutes=1):
        sec.add("note", "modified after creation", "warn")

    if "/Metadata" not in pdf.Root:
        sec.add("XMP", "none", "dim")
        return
    try:
        with pdf.open_metadata() as xmp:
            x_producer = xmp.get("pdf:Producer")
            x_created = xmp.get("xmp:CreateDate")
            x_tool = xmp.get("xmp:CreatorTool")
    except Exception:  # noqa: BLE001
        sec.add("XMP", "present but unreadable", "warn")
        return
    sec.add("XMP", "present", "dim")
    mismatches = []
    if x_producer and "/Producer" in info and _s(info["/Producer"]).strip() != str(x_producer).strip():
        mismatches.append(f"producer (XMP: {x_producer})")
    if x_created and created:
        try:
            xdt = datetime.fromisoformat(str(x_created).replace("Z", "+00:00"))
            if abs((xdt.replace(tzinfo=None) - created.replace(tzinfo=None)).total_seconds()) > 86400:
                mismatches.append(f"created date (XMP: {x_created})")
        except ValueError:
            pass
    if x_tool and "/Creator" not in info:
        sec.add("creator app", f"{x_tool} (from XMP)")
    if mismatches:
        sec.add("XMP mismatch", "; ".join(mismatches), "warn")


def _security_section(rep: Report, pdf: pikepdf.Pdf) -> None:
    sec = rep.section("Security")
    if not pdf.is_encrypted:
        sec.add("encrypted", "no")
        return
    enc = pdf.encryption
    sec.add("encrypted", f"yes ({enc.stream_method.name.upper()}, R{enc.R}, {enc.bits}-bit)", "warn")
    a = pdf.allow
    perms = {"print": a.print_highres or a.print_lowres, "copy text": a.extract,
             "edit": a.modify_other, "annotate": a.modify_annotation, "fill forms": a.modify_form}
    sec.add("permissions", ", ".join(f"{k} {'yes' if v else 'NO'}" for k, v in perms.items()))


def _iter_fields(fields):
    for f in fields:
        if "/Kids" in f and "/FT" not in f:
            yield from _iter_fields(f.Kids)
        else:
            yield f


def _structure_section(rep: Report, pdf: pikepdf.Pdf, data: bytes) -> None:
    sec = rep.section("Structure")
    sec.add("PDF version", pdf.pdf_version)
    sec.add("linearized", "yes" if pdf.is_linearized else "no")

    sizes: dict[str, list[int]] = {}
    for i, page in enumerate(pdf.pages, 1):
        box = [float(v) for v in page.mediabox]
        w, h = abs(box[2] - box[0]) * 25.4 / 72, abs(box[3] - box[1]) * 25.4 / 72
        if int(page.obj.get("/Rotate", 0)) % 180:
            w, h = h, w
        sizes.setdefault(paper_name(w, h), []).append(i)
    sec.add("pages", len(pdf.pages))
    for name, nums in sizes.items():
        label = "all" if len(sizes) == 1 else _ranges(nums)
        sec.add("page size", f"{name} ({label})")

    sec.add("objects", f"{len(pdf.objects):,}")
    sec.add("object streams", "yes" if b"/ObjStm" in data else "no")
    revisions = max(1, data.count(b"%%EOF") - (1 if pdf.is_linearized else 0))
    sec.add("revisions", revisions, "warn" if revisions > 1 else "")

    images: dict[tuple[int, int], tuple[int, float]] = {}
    fonts: dict[tuple[int, int], tuple[str, bool]] = {}
    annots = 0
    for page in pdf.pages:
        box = [float(v) for v in page.mediabox]
        pw = abs(box[2] - box[0]) / 72 or 1
        ph = abs(box[3] - box[1]) / 72 or 1
        try:
            for img in page.get_images().values():
                if img.objgen in images:
                    continue
                w, h = int(img.get("/Width", 0)), int(img.get("/Height", 0))
                images[img.objgen] = (len(img.read_raw_bytes()), max(w / pw, h / ph))
        except Exception:  # noqa: BLE001
            pass
        res = page.obj.get("/Resources", {})
        for fnt in (res.get("/Font", {}) or {}).values():
            if fnt.objgen in fonts:
                continue
            fonts[fnt.objgen] = (_s(fnt.get("/BaseFont", "?")).lstrip("/"), _font_embedded(fnt))
        annots += len(page.obj.get("/Annots", []))

    if images:
        total = sum(b for b, _ in images.values())
        top = max(d for _, d in images.values())
        sec.add("images", f"{len(images)} ({human(total)}, up to ~{top:.0f} DPI)")
    else:
        sec.add("images", 0)
    if fonts:
        not_emb = sorted({n for n, e in fonts.values() if not e})
        val = f"{len(fonts)} ({len(fonts) - len(not_emb)} embedded)"
        sec.add("fonts", val, "warn" if not_emb else "")
        if not_emb:
            sec.add("not embedded", ", ".join(not_emb[:6]) + (" ..." if len(not_emb) > 6 else ""), "warn")
    else:
        sec.add("fonts", 0)

    acro = pdf.Root.get("/AcroForm")
    nfields = len(list(_iter_fields(acro.Fields))) if acro is not None and "/Fields" in acro else 0
    sec.add("form fields", nfields)
    sec.add("attachments", len(pdf.attachments))
    js = b"/JavaScript" in data or b"/JS" in data
    sec.add("JavaScript", "yes" if js else "no", "warn" if js else "")
    sec.add("annotations", annots)


def _font_embedded(fnt) -> bool:
    try:
        if fnt.get("/Subtype") == "/Type3":
            return True
        desc = fnt.get("/FontDescriptor")
        if desc is None and "/DescendantFonts" in fnt:
            desc = fnt.DescendantFonts[0].get("/FontDescriptor")
        return desc is not None and any(k in desc for k in ("/FontFile", "/FontFile2", "/FontFile3"))
    except Exception:  # noqa: BLE001
        return False


def _ranges(nums: list[int]) -> str:
    out, start, prev = [], nums[0], nums[0]
    for n in nums[1:] + [None]:
        if n is not None and n == prev + 1:
            prev = n
            continue
        out.append(f"p{start}" if start == prev else f"p{start}-{prev}")
        if n is not None:
            start = prev = n
    return ", ".join(out)


def _sig_pages(pdf: pikepdf.Pdf) -> dict[str, int]:
    """Map signature field name -> page number of its widget."""
    pages: dict[str, int] = {}
    for i, page in enumerate(pdf.pages, 1):
        for a in page.obj.get("/Annots", []):
            try:
                if a.get("/Subtype") != "/Widget":
                    continue
                node = a
                while node is not None and "/T" not in node:
                    node = node.get("/Parent")
                if node is not None:
                    pages.setdefault(_s(node.T), i)
            except Exception:  # noqa: BLE001
                continue
    return pages


def load_certs(path: Path) -> list:
    """Load X.509 certificates from a PEM (one or many) or DER file."""
    from asn1crypto import pem, x509

    data = path.read_bytes()
    if pem.detect(data):
        return [x509.Certificate.load(der) for _, _, der in pem.unarmor(data, multiple=True)]
    return [x509.Certificate.load(data)]


def _signature_section(rep: Report, src: Path, pdf: pikepdf.Pdf | None, extra_roots: list) -> None:
    sec = rep.section("Signatures")
    logging.getLogger("pyhanko").setLevel(logging.CRITICAL)
    logging.getLogger("pyhanko_certvalidator").setLevel(logging.CRITICAL)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from pyhanko.pdf_utils.reader import PdfFileReader
        from pyhanko.sign.validation.errors import SignatureValidationError
        from pyhanko.sign.validation import validate_pdf_signature
        from pyhanko_certvalidator import ValidationContext

        try:
            with open(src, "rb") as fh:
                reader = PdfFileReader(fh, strict=False)
                sigs = list(reader.embedded_signatures)
                if not sigs:
                    sec.add("digital", "none")
                    sec.add("note", "a visible signature may only be a pasted image (no proof)", "dim")
                    return
                pages = _sig_pages(pdf) if pdf is not None else {}
                for n, sig in enumerate(sigs, 1):
                    _one_signature(rep, sec, n, sig, pages, validate_pdf_signature,
                                   _context(ValidationContext, extra_roots), SignatureValidationError,
                                   bool(extra_roots))
        except Exception as e:  # noqa: BLE001
            sec.add("error", f"couldn't read signatures: {e}", "bad")


def _context(VC, extra_roots):  # noqa: N803
    # Default trust list: the operating system's (web/TLS) roots. --trust adds to it.
    if extra_roots:
        return lambda: VC(allow_fetching=False, extra_trust_roots=extra_roots)
    return lambda: VC(allow_fetching=False)


def _one_signature(rep, sec, n, sig, pages, validate, make_vc, SVE, extra) -> None:  # noqa: N803
    obj = sig.sig_object
    name = sig.field_name or f"#{n}"
    sec.add(f"signature {n}", name + (f" (page {pages[name]})" if name in pages else ""), "head")
    try:
        st = validate(sig, make_vc())
    except SVE as e:
        rep.invalid_signature = True
        sec.add("status", f"INVALID ({e})", "bad")
        return
    except Exception as e:  # noqa: BLE001
        rep.invalid_signature = True
        sec.add("status", f"INVALID (couldn't validate: {e})", "bad")
        return

    sec.add("signer", st.signing_cert.subject.human_friendly)
    when = st.signer_reported_dt or sig.self_reported_timestamp
    sec.add("signed at", fmt_date(when))
    if getattr(st, "timestamp_validity", None) is not None:
        sec.add("timestamp", fmt_date(st.timestamp_validity.timestamp) + " (TSA)")
    for key, label in (("/Reason", "reason"), ("/Location", "location")):
        if key in obj and _s(obj[key]).strip():
            sec.add(label, _s(obj[key]).strip())
    sec.add("type", _s(obj.get("/SubFilter", "?")).lstrip("/"), "dim")

    ok = st.intact and st.valid
    sec.add("integrity", "intact (unchanged since signing)" if ok else "BROKEN: changed since signing or bad signature",
            "good" if ok else "bad")

    cov = st.coverage.name if st.coverage is not None else "?"
    mod = st.modification_level.name if st.modification_level is not None else "?"
    partial = False
    if cov == "ENTIRE_FILE":
        sec.add("coverage", "whole file", "good")
    elif cov == "ENTIRE_REVISION":
        if mod in ("NONE", "LTA_UPDATES"):
            sec.add("coverage", "whole file (only timestamps/validation data added later)", "good")
        else:
            partial = True
            sec.add("coverage", f"PARTIAL: changes added after signing ({mod.lower().replace('_', ' ')})", "warn")
    else:
        partial = True
        sec.add("coverage", f"PARTIAL ({cov.lower()})", "warn")

    where = "system trust list" + (" + --trust" if extra else "")
    if st.trusted:
        sec.add("identity", f"trusted ({where})", "good")
    else:
        sec.add("identity", f"not verified (signer's CA isn't in the {where})", "warn")

    if not ok:
        rep.invalid_signature = True
        sec.add("status", "INVALID", "bad")
    elif partial:
        sec.add("status", "VALID, PARTIAL", "warn")
    elif not st.trusted:
        sec.add("status", "VALID, UNTRUSTED", "warn")
    else:
        sec.add("status", "VALID", "good")


# ---------------------------------------------------------------- entry


def inspect(src: Path, extra_roots: list | None = None) -> Report:
    extra_roots = extra_roots or []
    rep = Report(src)
    data = src.read_bytes()
    _file_section(rep, data)
    try:
        pdf = pikepdf.open(src)
    except pikepdf.PasswordError:
        rep.section("Security").add("encrypted", "yes, password required (rest of the report is locked)", "warn")
        _signature_section(rep, src, None, extra_roots)
        return rep
    except Exception as e:  # noqa: BLE001
        rep.unreadable = True
        rep.section("Error").add("unreadable", str(e), "bad")
        return rep
    with pdf:
        _metadata_section(rep, pdf)
        _security_section(rep, pdf)
        _structure_section(rep, pdf, data)
        _signature_section(rep, src, pdf, extra_roots)
    return rep
