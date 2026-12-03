"""Stage 7: image bytes and the cover."""

from __future__ import annotations

import logging
import math
from collections import Counter
from pathlib import Path

import pymupdf

from .model import ImageRef, PageData, Paragraph

log = logging.getLogger(__name__)

RAW_COPY_EXT = {"jpeg", "jpg", "png"}


def _jpeg_bytes(pix: pymupdf.Pixmap, quality: int = 85) -> bytes:
    try:
        return pix.tobytes("jpeg", jpg_quality=quality)
    except TypeError:  # older signature
        return pix.tobytes("jpeg")


def _pixmap_for(doc: pymupdf.Document, xref: int) -> pymupdf.Pixmap | None:
    try:
        pix = pymupdf.Pixmap(doc, xref)
    except Exception as exc:
        log.debug("cannot build pixmap for xref %d: %s", xref, exc)
        return None
    if pix.n - pix.alpha >= 4 or (pix.colorspace is not None and pix.colorspace.name not in ("DeviceRGB", "DeviceGray")):
        try:
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        except Exception as exc:
            log.debug("colour conversion failed for xref %d: %s", xref, exc)
            return None
    return pix


def _shrink(pix: pymupdf.Pixmap, max_px: int) -> pymupdf.Pixmap:
    longest = max(pix.width, pix.height)
    if longest <= max_px:
        return pix
    n = int(math.ceil(math.log2(longest / max_px)))
    if n > 0:
        pix.shrink(n)
    return pix


def _encode(pix: pymupdf.Pixmap) -> tuple[bytes, str]:
    if pix.alpha:
        return pix.tobytes("png"), "png"
    if pix.width * pix.height > 250_000:
        return _jpeg_bytes(pix), "jpg"
    return pix.tobytes("png"), "png"


def load_image(doc: pymupdf.Document, ref: ImageRef, max_px: int) -> bool:
    """Fill ``ref.data``/``ref.ext``; return False if the image is unusable."""
    try:
        info = doc.extract_image(ref.xref)
    except Exception as exc:
        log.debug("extract_image failed for xref %d: %s", ref.xref, exc)
        info = None
    if info:
        ext = str(info.get("ext", "")).lower()
        w, h = int(info.get("width", 0)), int(info.get("height", 0))
        cs = str(info.get("cs-name", "")).lower()
        simple = ext in RAW_COPY_EXT and not info.get("smask") and "cmyk" not in cs and info.get("colorspace", 3) in (1, 3)
        if simple and max(w, h) <= max_px and ext != "png":
            ref.data = info["image"]
            ref.ext = "jpg" if ext in ("jpeg", "jpg") else ext
            ref.width, ref.height = w, h
            return True
    pix = _pixmap_for(doc, ref.xref)
    if pix is None:
        return False
    if info and info.get("smask"):
        try:
            mask = pymupdf.Pixmap(doc, int(info["smask"]))
            if mask.width == pix.width and mask.height == pix.height:
                pix = pymupdf.Pixmap(pix, mask)
        except Exception as exc:
            log.debug("soft mask failed for xref %d: %s", ref.xref, exc)
    pix = _shrink(pix, max_px)
    if pix.width < 2 or pix.height < 2:
        return False
    ref.data, ref.ext = _encode(pix)
    ref.width, ref.height = pix.width, pix.height
    return True


def materialize_images(
    doc: pymupdf.Document,
    paras: list[Paragraph],
    pages: list[PageData],
    max_px: int = 1600,
) -> tuple[list[ImageRef], list[str]]:
    """Load the bytes of every image paragraph; drop decorations and
    backgrounds; assign file names.  Returns (unique images, notes)."""
    notes: list[str] = []
    page_count = len(pages)
    page_lookup = {p.index: p for p in pages}
    pages_per_xref: Counter[int] = Counter()
    for page in pages:
        for xref in {im.xref for im in page.images}:
            pages_per_xref[xref] += 1
    decoration_limit = max(3, int(0.2 * page_count))

    loaded: dict[int, ImageRef] = {}
    unique: list[ImageRef] = []
    dropped_decor = dropped_bg = failed = 0
    keep: list[Paragraph] = []
    for p in paras:
        if p.kind != "image" or p.image is None:
            keep.append(p)
            continue
        ref = p.image
        if pages_per_xref[ref.xref] > decoration_limit and page_count >= 4:
            dropped_decor += 1
            continue
        page = page_lookup.get(ref.page)
        if page is not None:
            area = (ref.bbox[2] - ref.bbox[0]) * (ref.bbox[3] - ref.bbox[1])
            text_chars = sum(ln.nchars for ln in page.text_lines)
            if area >= 0.8 * page.width * page.height and text_chars >= 200:
                dropped_bg += 1
                continue
        if ref.xref in loaded:
            p.image = loaded[ref.xref]
            keep.append(p)
            continue
        if not load_image(doc, ref, max_px):
            failed += 1
            continue
        ref.name = f"img{len(unique) + 1:04d}.{ref.ext}"
        loaded[ref.xref] = ref
        unique.append(ref)
        keep.append(p)
    paras[:] = keep
    if dropped_decor:
        notes.append(f"{dropped_decor} repeated decorative images (logos, rules) were dropped.")
    if dropped_bg:
        notes.append(f"{dropped_bg} full-page background images were dropped.")
    if failed:
        notes.append(f"{failed} images could not be decoded and were skipped.")
    return unique, notes


# ------------------------------------------------------------------ cover


def render_page_jpeg(doc: pymupdf.Document, pno: int, dpi: int = 150) -> bytes:
    page = doc[pno]
    pix = page.get_pixmap(dpi=dpi, alpha=False)
    pix = _shrink(pix, 2000)
    return _jpeg_bytes(pix, 88)


def cover_from_file(path: str | Path) -> tuple[bytes, str]:
    p = Path(path)
    data = p.read_bytes()
    ext = p.suffix.lower().lstrip(".")
    if ext in ("jpg", "jpeg"):
        return data, "image/jpeg"
    if ext == "png":
        return data, "image/png"
    # anything else: let MuPDF decode it and re-encode as JPEG
    pix = pymupdf.Pixmap(data)
    if pix.alpha:
        pix = pymupdf.Pixmap(pix, 0)
    return _jpeg_bytes(pix, 88), "image/jpeg"


def decide_cover(doc: pymupdf.Document, pages: list[PageData], mode: str) -> tuple[tuple[bytes, str] | None, bool]:
    """Return ((bytes, media type) or None, drop_first_page_text).

    ``mode``: ``auto``, ``first-page``, ``none`` or a path to an image file.
    """
    if mode == "none":
        return None, False
    if mode not in ("auto", "first-page"):
        return cover_from_file(mode), False
    if not pages:
        return None, False
    first = pages[0]
    words = sum(len(ln.text.split()) for ln in first.text_lines)
    page_area = max(first.width * first.height, 1.0)
    big_image = any((im.bbox[2] - im.bbox[0]) * (im.bbox[3] - im.bbox[1]) >= 0.5 * page_area for im in first.images)
    if mode == "first-page" or words < 150 or big_image:
        try:
            data = render_page_jpeg(doc, first.index)
        except Exception as exc:
            log.warning("could not render the cover page: %s", exc)
            return None, False
        return (data, "image/jpeg"), words < 60
    return None, False
