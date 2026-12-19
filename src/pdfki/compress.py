"""The compress command's engine: shrink images and clean up structure."""

from __future__ import annotations

import io
from pathlib import Path

import pikepdf
from PIL import Image

SUFFIX = ".pdfki.pdf"
MIN_IMAGE_SIDE = 64  # skip tiny images (icons, bullets); not worth it


def dpi_for_quality(quality: int) -> int:
    """Target max image DPI, derived from quality."""
    if quality >= 90:
        return 300
    if quality >= 70:
        return 200
    if quality >= 50:
        return 150
    if quality >= 30:
        return 110
    return 80


def _page_size_inches(page: pikepdf.Page) -> tuple[float, float]:
    box = [float(v) for v in page.mediabox]
    return abs(box[2] - box[0]) / 72, abs(box[3] - box[1]) / 72


def _recompress_image(obj: pikepdf.Stream, quality: int, max_dpi: int, page_in: tuple[float, float]) -> bool:
    """Re-encode one image XObject as JPEG. Returns True if replaced."""
    if obj.get("/ImageMask", False) or obj.get("/BitsPerComponent", 8) == 1:
        return False  # stencil / bilevel (CCITT, JBIG2): JPEG makes them worse
    w, h = int(obj.get("/Width", 0)), int(obj.get("/Height", 0))
    if min(w, h) < MIN_IMAGE_SIDE:
        return False

    try:
        pil = pikepdf.PdfImage(obj).as_pil_image()
    except Exception:
        return False  # unsupported encoding/colorspace; leave as is

    if pil.mode in ("1", "L", "LA", "I", "I;16", "F"):
        pil, colorspace = pil.convert("L"), pikepdf.Name.DeviceGray
    else:
        pil, colorspace = pil.convert("RGB"), pikepdf.Name.DeviceRGB

    # The image can't be larger than the page, so this is the lowest DPI it could
    # be shown at. Downsampling against it never drops below max_dpi on paper.
    pw, ph = page_in
    if pw > 0 and ph > 0:
        dpi = max(w / pw, h / ph)
        if dpi > max_dpi * 1.1:
            scale = max_dpi / dpi
            pil = pil.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)

    buf = io.BytesIO()
    pil.save(buf, format="JPEG", quality=quality, optimize=True)
    data = buf.getvalue()

    if len(data) >= len(obj.read_raw_bytes()):
        return False  # don't make it bigger

    obj.write(data, filter=pikepdf.Name.DCTDecode)
    obj.Width, obj.Height = pil.width, pil.height
    obj.ColorSpace = colorspace
    obj.BitsPerComponent = 8
    for key in ("/DecodeParms", "/Decode"):
        if key in obj:
            del obj[key]
    return True


def compress_bytes(src: Path, quality: int, images: bool = True) -> bytes:
    """Compress a PDF and return the result in memory."""
    max_dpi = dpi_for_quality(quality)
    with pikepdf.open(src) as pdf:
        if images:
            seen: set[tuple[int, int]] = set()
            for page in pdf.pages:
                page_in = _page_size_inches(page)
                for img in page.get_images().values():
                    key = img.objgen
                    if key in seen or key == (0, 0):
                        continue
                    seen.add(key)
                    _recompress_image(img, quality, max_dpi, page_in)
        pdf.remove_unreferenced_resources()
        if "/Metadata" in pdf.Root:
            del pdf.Root.Metadata
        out = io.BytesIO()
        pdf.save(
            out,
            compress_streams=True,
            recompress_flate=True,
            object_stream_mode=pikepdf.ObjectStreamMode.generate,
        )
        return out.getvalue()


def compress_to_size(src: Path, target: int) -> tuple[bytes, int, bool]:
    """Binary-search the highest quality that fits. Returns (data, quality, fits)."""
    lo, hi = 5, 95
    best: tuple[bytes, int] | None = None
    smallest: tuple[bytes, int] | None = None
    while lo <= hi:
        q = (lo + hi) // 2
        data = compress_bytes(src, q)
        if smallest is None or len(data) < len(smallest[0]):
            smallest = (data, q)
        if len(data) <= target:
            best = (data, q)
            lo = q + 1
        else:
            hi = q - 1
    if best:
        return best[0], best[1], True
    assert smallest is not None
    return smallest[0], smallest[1], False




def output_path(src: Path, out: str | None, many: bool) -> Path:
    default_name = src.name[: -len(".pdf")] + SUFFIX if src.name.lower().endswith(".pdf") else src.name + SUFFIX
    if out is None:
        return src.with_name(default_name)
    o = Path(out)
    if many or out.endswith(("/", "\\")) or o.is_dir():
        o.mkdir(parents=True, exist_ok=True)
        return o / src.name
    return o


