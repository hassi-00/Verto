"""The conversion pipeline, end to end.

``analyze_pdf`` runs every understanding stage and returns an ``Analysis``
that both ``convert`` (to build the EPUB) and ``inspect_report`` (to explain
what was detected) consume.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import pymupdf

from .analyze import DocStats, compute_stats, font_stats, mark_footnotes, mark_running_lines
from .chapters import split_chapters
from .epub import write_epub
from .extract import ExtractStats, extract_document, looks_scanned
from .headings import apply_outline, detect_headings
from .html import RenderOptions
from .images import decide_cover, materialize_images
from .layout import layout_page
from .metadata import clean_meta_author, detect_language, guess_title, make_identifier
from .model import Book, ImageRef, PageData, Paragraph
from .paragraphs import body_stream, build_paragraphs, build_vocab
from .validate import verify_structure

log = logging.getLogger(__name__)

Progress = Callable[[str], None]


class ConversionError(Exception):
    """A problem the user can act on (wrong file, scanned PDF, bad options)."""


@dataclass
class ConversionOptions:
    title: str | None = None
    author: str | None = None
    language: str | None = None
    cover: str = "auto"  # auto | first-page | none | path to an image
    pages: str | None = None  # e.g. "1-120,130-"
    images: bool = True
    image_max_px: int = 1600
    toc: str = "auto"  # auto | outline | headings | none
    split_level: int = 2
    keep_running: bool = False  # keep running headers / footers / page numbers
    footnotes: bool = True
    password: str | None = None


@dataclass
class Analysis:
    pdf_path: Path
    doc: pymupdf.Document
    pages: list[PageData]
    xstats: ExtractStats
    stats: DocStats
    paras: list[Paragraph]
    footnotes: dict[int, list[Paragraph]]
    outline: list[tuple[int, str, int]]
    outline_used: bool
    outline_matched: int
    meta: dict
    cover: tuple[bytes, str] | None
    cover_note: str
    notes: list[str] = field(default_factory=list)


@dataclass
class ConversionResult:
    output: Path
    title: str
    author: str | None
    language: str
    chapters: int
    images: int
    pages: int
    warnings: list[str]
    seconds: float


# ------------------------------------------------------------------ helpers


def parse_pages(spec: str, npages: int) -> list[int]:
    """'1-10,15,20-' -> 0-based page indices (1-based in the spec)."""
    out: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d+)?\s*-\s*(\d+)?", part)
        if m and "-" in part:
            a = int(m.group(1)) if m.group(1) else 1
            b = int(m.group(2)) if m.group(2) else npages
        elif part.isdigit():
            a = b = int(part)
        else:
            raise ConversionError(f"Bad page range: {part!r}")
        a = max(1, a)
        b = min(npages, b)
        if a > b:
            continue
        out.extend(range(a - 1, b))
    seen: set[int] = set()
    uniq = [i for i in out if not (i in seen or seen.add(i))]
    if not uniq:
        raise ConversionError(f"Page range {spec!r} selects no pages (the file has {npages}).")
    return uniq


def open_document(path: str | Path, password: str | None = None) -> pymupdf.Document:
    p = Path(path)
    if not p.is_file():
        raise ConversionError(f"File not found: {p}")
    try:
        doc = pymupdf.open(p)
    except Exception as exc:
        raise ConversionError(f"Cannot open {p.name}: {exc}") from exc
    if doc.needs_pass:
        if not password or not doc.authenticate(password):
            doc.close()
            raise ConversionError(f"{p.name} is encrypted; pass the password with --password.")
    if doc.page_count == 0:
        doc.close()
        raise ConversionError(f"{p.name} has no pages.")
    return doc


def _pdf_date(value: str | None) -> str | None:
    if not value:
        return None
    m = re.match(r"D:(\d{4})(\d{2})?(\d{2})?", value)
    if not m:
        return None
    y, mo, d = m.group(1), m.group(2) or "01", m.group(3) or "01"
    if not (1 <= int(mo) <= 12 and 1 <= int(d) <= 31):
        return y
    return f"{y}-{mo}-{d}"


# ----------------------------------------------------------------- analysis


def analyze_pdf(pdf_path: str | Path, options: ConversionOptions, progress: Progress | None = None) -> Analysis:
    def report(msg: str) -> None:
        log.info(msg)
        if progress:
            progress(msg)

    path = Path(pdf_path)
    doc = open_document(path, options.password)
    page_indices = parse_pages(options.pages, doc.page_count) if options.pages else None
    report(f"Extracting text from {len(page_indices) if page_indices else doc.page_count} pages…")
    pages, xstats = extract_document(doc, page_indices, with_images=options.images)
    if looks_scanned(pages, xstats):
        doc.close()
        raise ConversionError(
            f"{path.name} looks like a scanned PDF (page images without a text layer). "
            "Run OCR first (for example with OCRmyPDF) and convert the result."
        )
    if not any(p.text_lines for p in pages):
        doc.close()
        raise ConversionError(f"{path.name} contains no extractable text.")

    report("Analysing layout and typography…")
    body_size, _, _, _ = font_stats(pages)
    for page in pages:
        layout_page(page, body_size)
    stats = compute_stats(pages)
    if not options.keep_running:
        mark_running_lines(pages, stats)
    if options.footnotes:
        mark_footnotes(pages, stats)
    running, notes_count = stats.running_lines, stats.footnote_lines
    stats = compute_stats(pages)  # body-only statistics now that furniture is tagged
    stats.running_lines, stats.footnote_lines = running, notes_count

    cover, drop_first = decide_cover(doc, pages, options.cover)
    cover_note = "none"
    if cover is not None:
        cover_note = "from file" if options.cover not in ("auto", "first-page") else "rendered from the first page"
        if drop_first:
            cover_note += " (its text was not kept as a chapter)"
            for ln in pages[0].lines:
                if ln.kind == "text":
                    ln.role = "dropped"
            pages[0].lines = [ln for ln in pages[0].lines if ln.kind == "text"]
            pages[0].images = []

    report("Rebuilding paragraphs…")
    vocab = build_vocab(pages)
    heights = {p.index: p.height for p in pages}
    paras = build_paragraphs(body_stream(pages), stats, vocab, heights)
    footnotes: dict[int, list[Paragraph]] = {}
    for page in pages:
        fl = [ln for ln in page.lines if ln.kind == "text" and ln.role == "footnote"]
        if fl:
            fps = build_paragraphs(fl, stats, vocab, heights)
            for fp in fps:
                fp.kind = "footnote"
            if fps:
                footnotes[page.index] = fps

    report("Detecting chapters…")
    outline: list[tuple[int, str, int]] = []
    if options.toc in ("auto", "outline"):
        page_set = {p.index for p in pages}
        try:
            raw = doc.get_toc(simple=True)
        except Exception as exc:  # pragma: no cover - defensive
            log.debug("get_toc failed: %s", exc)
            raw = []
        for entry in raw:
            level, title, pno = int(entry[0]), str(entry[1]), int(entry[2])
            if pno >= 1 and (pno - 1) in page_set and title.strip():
                outline.append((level, title, pno - 1))
    detect_headings(paras, stats)
    outline_used = options.toc == "outline" or (options.toc == "auto" and len(outline) >= 2)
    matched = 0
    notes: list[str] = list(xstats.notes)
    if outline_used and outline:
        matched = apply_outline(paras, outline)
    elif options.toc == "outline":
        outline_used = False
        notes.append("The PDF has no outline (bookmarks); chapters were detected from the typography instead.")

    meta = dict(doc.metadata or {})
    return Analysis(
        pdf_path=path,
        doc=doc,
        pages=pages,
        xstats=xstats,
        stats=stats,
        paras=paras,
        footnotes=footnotes,
        outline=outline,
        outline_used=outline_used,
        outline_matched=matched,
        meta=meta,
        cover=cover,
        cover_note=cover_note,
        notes=notes,
    )


# --------------------------------------------------------------------- book


def _mark_captions(paras: list[Paragraph], stats: DocStats) -> None:
    prev: Paragraph | None = None
    for p in paras:
        if prev is not None and prev.kind == "image" and p.kind == "p" and p.nlines <= 3:
            if p.size < stats.body_size - 0.4 or p.italic or p.centered:
                p.kind = "caption"
        prev = p


def build_book(an: Analysis, options: ConversionOptions, progress: Progress | None = None) -> tuple[Book, RenderOptions]:
    def report(msg: str) -> None:
        log.info(msg)
        if progress:
            progress(msg)

    paras = an.paras
    title = options.title or guess_title(an.meta.get("title"), paras, an.pdf_path)
    author = options.author or clean_meta_author(an.meta.get("author"))
    sample = " ".join(p.text for p in paras if p.kind == "p")[:200_000]
    language = options.language or detect_language(sample)

    images: list[ImageRef] = []
    if options.images:
        report("Extracting images…")
        images, img_notes = materialize_images(an.doc, paras, an.pages, options.image_max_px)
        an.notes.extend(img_notes)
    else:
        paras[:] = [p for p in paras if p.kind != "image"]
    _mark_captions(paras, an.stats)

    split_level = 0 if options.toc == "none" else options.split_level
    chapters = split_chapters(paras, an.footnotes, split_level, title, an.outline_used)

    book = Book(
        title=title,
        language=language,
        identifier=make_identifier(an.pdf_path),
        author=author,
        chapters=chapters,
        images=images,
        cover=an.cover,
        warnings=list(an.notes),
        date=_pdf_date(an.meta.get("creationDate")),
    )
    render = RenderOptions(
        use_italic=an.stats.italic_fraction < 0.5,
        use_bold=an.stats.bold_fraction < 0.5,
        indent_style=an.stats.indent > 0,
    )
    return book, render


# ------------------------------------------------------------------ convert


def default_output(pdf_path: str | Path, out: str | Path | None) -> Path:
    src = Path(pdf_path)
    if out is None:
        return src.with_suffix(".epub")
    outp = Path(out)
    if outp.is_dir() or str(out).endswith(("/", "\\")):
        return outp / (src.stem + ".epub")
    return outp


def convert(
    pdf_path: str | Path,
    out_path: str | Path | None = None,
    options: ConversionOptions | None = None,
    progress: Progress | None = None,
) -> ConversionResult:
    t0 = time.monotonic()
    options = options or ConversionOptions()
    an = analyze_pdf(pdf_path, options, progress)
    try:
        book, render = build_book(an, options, progress)
        out = default_output(pdf_path, out_path)
        if progress:
            progress(f"Writing {out.name}…")
        log.info("writing %s", out)
        write_epub(book, out, render)
    finally:
        an.doc.close()
    problems = verify_structure(out)
    if problems:
        raise ConversionError("Internal error, the EPUB failed its self-check: " + "; ".join(problems))
    return ConversionResult(
        output=out,
        title=book.title,
        author=book.author,
        language=book.language,
        chapters=len(book.chapters),
        images=len(book.images),
        pages=len(an.pages),
        warnings=book.warnings,
        seconds=time.monotonic() - t0,
    )


# ------------------------------------------------------------------ inspect


def inspect_report(an: Analysis, options: ConversionOptions) -> str:
    st = an.stats
    lines: list[str] = []
    lines.append(f"File: {an.pdf_path}")
    lines.append(f"Pages analysed: {len(an.pages)}  (page size {st.page_width:.0f}x{st.page_height:.0f} pt)")
    lines.append(f"Body text: {st.body_font or '?'} {st.body_size:g} pt, line pitch {st.pitch:.1f} pt")
    lines.append(f"Justified: {'yes' if st.justified else 'no'}   First-line indent: {st.indent:.1f} pt")
    lines.append(f"Bold/italic share: {st.bold_fraction:.0%} / {st.italic_fraction:.0%}")
    title = options.title or guess_title(an.meta.get("title"), an.paras, an.pdf_path)
    author = options.author or clean_meta_author(an.meta.get("author"))
    sample = " ".join(p.text for p in an.paras if p.kind == "p")[:200_000]
    lines.append(f"Title: {title}")
    lines.append(f"Author: {author or '(unknown)'}")
    lines.append(f"Language: {options.language or detect_language(sample)}")
    lines.append(f"Cover: {an.cover_note}")
    lines.append("")
    if st.running_lines:
        lines.append("Running headers/footers/page numbers removed:")
        for sample_text, count in st.running_lines[:12]:
            lines.append(f"  [{count:>3} pages] {sample_text[:70]}")
    else:
        lines.append("Running headers/footers: none detected")
    if st.footnote_lines:
        lines.append(f"Footnote lines moved to chapter ends: {st.footnote_lines}")
    lines.append("")
    if an.outline:
        state = "used for the table of contents" if an.outline_used else "ignored"
        lines.append(f"PDF outline: {len(an.outline)} entries ({state}, {an.outline_matched} placed)")
    else:
        lines.append("PDF outline: none")
    heads = [p for p in an.paras if p.kind == "heading"]
    lines.append(f"Headings detected: {len(heads)}")
    for p in heads[:60]:
        mark = "*" if (not an.outline_used or p.in_toc) else " "
        lines.append(f"  {mark} h{p.level}  p.{p.page + 1:<4} {(p.toc_title or p.text)[:70]}")
    if len(heads) > 60:
        lines.append(f"  … {len(heads) - 60} more")
    n_img = sum(1 for p in an.paras if p.kind == "image")
    n_par = sum(1 for p in an.paras if p.kind == "p")
    lines.append("")
    lines.append(f"Paragraphs: {n_par}   Images in flow: {n_img}")
    if an.notes:
        lines.append("")
        lines.append("Notes:")
        for n in an.notes:
            lines.append(f"  - {n}")
    return "\n".join(lines)
