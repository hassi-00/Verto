"""Stage 1: pull raw text spans and images out of the PDF with PyMuPDF.

Nothing here tries to understand the document; it only normalises what the
PDF gives us (coordinates in the rotated page frame, ligatures expanded,
junk characters removed) and hands it on.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field

import pymupdf

from .model import ImageRef, Line, PageData, Span

log = logging.getLogger(__name__)

# No TEXT_PRESERVE_LIGATURES: we want "fi", not U+FB01.
TEXT_FLAGS = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP

_LIGATURES = {
    "ﬀ": "ff",
    "ﬁ": "fi",
    "ﬂ": "fl",
    "ﬃ": "ffi",
    "ﬄ": "ffl",
    "ﬅ": "st",
    "ﬆ": "st",
}
_SPACES = {
    " ": " ",
    " ": " ",
    " ": " ",
    " ": " ",
    " ": " ",
    " ": " ",
    " ": " ",
    " ": " ",
    " ": " ",
    " ": " ",
    " ": " ",
    " ": " ",
    "　": " ",
    "\t": " ",
}
_DROP_CHARS = re.compile("[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f﻿￾￿​‌‍⁠]")
_PUA = re.compile("[-\U000f0000-\U000ffffd\U00100000-\U0010fffd]")
_REPLACEMENT = "�"


@dataclass
class ExtractStats:
    pua_chars: int = 0
    replacement_chars: int = 0
    vertical_lines: int = 0
    empty_pages: int = 0
    pages: int = 0
    pages_with_text: int = 0
    full_page_images: int = 0
    notes: list[str] = field(default_factory=list)


def clean_text(text: str, stats: ExtractStats | None = None) -> str:
    """Normalise a span's text without touching its meaning."""
    if not text:
        return ""
    for k, v in _LIGATURES.items():
        if k in text:
            text = text.replace(k, v)
    for k, v in _SPACES.items():
        if k in text:
            text = text.replace(k, v)
    if _DROP_CHARS.search(text):
        text = _DROP_CHARS.sub("", text)
    n_pua = len(_PUA.findall(text))
    if n_pua:
        text = _PUA.sub("", text)
        if stats:
            stats.pua_chars += n_pua
    n_rep = text.count(_REPLACEMENT)
    if n_rep:
        text = text.replace(_REPLACEMENT, "")
        if stats:
            stats.replacement_chars += n_rep
    # Decomposed accents (e + combining acute) -> composed form
    if any(unicodedata.combining(ch) for ch in text):
        text = unicodedata.normalize("NFC", text)
    return text


def _rect(bbox, matrix) -> tuple[float, float, float, float]:
    r = pymupdf.Rect(bbox)
    if matrix is not None:
        r = r * matrix
        r.normalize()
    return (float(r.x0), float(r.y0), float(r.x1), float(r.y1))


def _point(pt, matrix) -> tuple[float, float]:
    p = pymupdf.Point(pt)
    if matrix is not None:
        p = p * matrix
    return (float(p.x), float(p.y))


def extract_page(doc: pymupdf.Document, pno: int, stats: ExtractStats, with_images: bool = True) -> PageData:
    page = doc[pno]
    rotation = page.rotation
    matrix = page.rotation_matrix if rotation else None
    rect = page.rect
    width, height = float(rect.width), float(rect.height)

    lines: list[Line] = []
    data = page.get_text("dict", flags=TEXT_FLAGS)
    for block in data.get("blocks", []):
        if block.get("type") != 0:
            continue
        for ln in block.get("lines", []):
            direction = ln.get("dir", (1.0, 0.0))
            if matrix is not None:
                d = pymupdf.Point(direction) * pymupdf.Matrix(matrix.a, matrix.b, matrix.c, matrix.d, 0, 0)
                direction = (float(d.x), float(d.y))
            if abs(direction[0]) < 0.9:  # vertical / rotated text (watermarks, spine text)
                stats.vertical_lines += 1
                continue
            spans: list[Span] = []
            for sp in ln.get("spans", []):
                text = clean_text(sp.get("text", ""), stats)
                if not text.strip():
                    continue
                size = float(sp.get("size", 0.0))
                if size <= 0.5:
                    continue
                spans.append(
                    Span(
                        text=text,
                        font=str(sp.get("font", "")),
                        size=size,
                        flags=int(sp.get("flags", 0)),
                        bbox=_rect(sp["bbox"], matrix),
                        origin=_point(sp.get("origin", (sp["bbox"][0], sp["bbox"][3])), matrix),
                        color=int(sp.get("color", 0)),
                    )
                )
            if spans:
                lines.append(Line(spans=spans, page=pno))

    images: list[ImageRef] = []
    if with_images:
        images = _page_images(page, matrix, width, height, stats)

    stats.pages += 1
    if lines:
        stats.pages_with_text += 1
    else:
        stats.empty_pages += 1
    return PageData(index=pno, width=width, height=height, lines=lines, images=images, rotation=rotation)


def _page_images(page, matrix, width, height, stats: ExtractStats) -> list[ImageRef]:
    out: list[ImageRef] = []
    try:
        infos = page.get_image_info(xrefs=True)
    except Exception as exc:  # pragma: no cover - defensive
        log.debug("image info failed on page %d: %s", page.number, exc)
        return out
    page_area = max(width * height, 1.0)
    for info in infos:
        xref = int(info.get("xref", 0) or 0)
        if xref <= 0:
            continue
        bbox = _rect(info["bbox"], matrix)
        w = bbox[2] - bbox[0]
        h = bbox[3] - bbox[1]
        if w < 12 or h < 12:
            continue  # bullets, rules, decorations
        area = w * h
        if area / page_area > 0.85:
            stats.full_page_images += 1
        out.append(ImageRef(page=page.number, bbox=bbox, xref=xref, width=int(info.get("width", 0)), height=int(info.get("height", 0))))
    return out


def extract_document(
    doc: pymupdf.Document,
    pages: list[int] | None = None,
    with_images: bool = True,
) -> tuple[list[PageData], ExtractStats]:
    stats = ExtractStats()
    indices = pages if pages is not None else list(range(len(doc)))
    result = [extract_page(doc, pno, stats, with_images) for pno in indices]
    if stats.pua_chars:
        stats.notes.append(f"{stats.pua_chars} characters had no Unicode mapping and were dropped (font without ToUnicode table).")
    if stats.replacement_chars:
        stats.notes.append(f"{stats.replacement_chars} unmappable characters (U+FFFD) were dropped.")
    if stats.vertical_lines:
        stats.notes.append(f"{stats.vertical_lines} vertical/rotated text lines were ignored.")
    return result, stats


def looks_scanned(pages: list[PageData], stats: ExtractStats) -> bool:
    """True when the PDF is mostly page images without a text layer."""
    if not pages:
        return False
    textless = sum(1 for p in pages if sum(ln.nchars for ln in p.text_lines) < 20)
    with_big_image = sum(
        1
        for p in pages
        if any((im.bbox[2] - im.bbox[0]) * (im.bbox[3] - im.bbox[1]) > 0.5 * p.width * p.height for im in p.images)
    )
    return textless >= 0.8 * len(pages) and with_big_image >= 0.5 * len(pages)
