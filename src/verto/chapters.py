"""Stage 6: split the paragraph stream into chapters and build the TOC."""

from __future__ import annotations

import logging

from .model import Chapter, Paragraph, TocEntry

log = logging.getLogger(__name__)

MAX_CHAPTER_CHARS = 250_000  # reading systems choke on very large XHTML files


def split_chapters(
    paras: list[Paragraph],
    footnotes_by_page: dict[int, list[Paragraph]],
    split_level: int,
    default_title: str,
    outline_only: bool,
) -> list[Chapter]:
    chapters: list[Chapter] = []
    current = Chapter(title=default_title, level=1)
    for p in paras:
        is_break = p.kind == "heading" and p.level <= split_level and (p.in_toc or not outline_only)
        if is_break:
            if current.paragraphs:
                chapters.append(current)
            current = Chapter(title=p.toc_title or p.text, level=p.level)
        current.paragraphs.append(p)
    if current.paragraphs:
        chapters.append(current)

    chapters = _merge_heading_only(chapters)
    chapters = _split_oversized(chapters)
    _attach_footnotes(chapters, footnotes_by_page)
    _number_and_anchor(chapters, outline_only)
    return chapters


def _has_content(ch: Chapter) -> bool:
    return any(p.kind not in ("heading", "subtitle") for p in ch.paragraphs)


def _merge_heading_only(chapters: list[Chapter]) -> list[Chapter]:
    """A section that holds nothing but its heading (a part title page)
    is folded into the chapter that follows it."""
    merged: list[Chapter] = []
    i = 0
    while i < len(chapters):
        ch = chapters[i]
        if not _has_content(ch) and i + 1 < len(chapters):
            nxt = chapters[i + 1]
            nxt.paragraphs = ch.paragraphs + nxt.paragraphs
            if ch.level < nxt.level:
                nxt.level = ch.level
            i += 1
            continue
        merged.append(ch)
        i += 1
    return merged


def _split_oversized(chapters: list[Chapter]) -> list[Chapter]:
    out: list[Chapter] = []
    for ch in chapters:
        if sum(p.nchars for p in ch.paragraphs) <= MAX_CHAPTER_CHARS:
            out.append(ch)
            continue
        part = Chapter(title=ch.title, level=ch.level)
        acc = 0
        n = 1
        for p in ch.paragraphs:
            if acc >= MAX_CHAPTER_CHARS and p.kind in ("p", "heading"):
                out.append(part)
                n += 1
                part = Chapter(title=f"{ch.title} ({n})", level=ch.level)
                acc = 0
            part.paragraphs.append(p)
            acc += p.nchars
        out.append(part)
    return out


def _attach_footnotes(chapters: list[Chapter], notes: dict[int, list[Paragraph]]) -> None:
    if not notes:
        return
    pending = dict(notes)
    for ch in chapters:
        pages: set[int] = set()
        for p in ch.paragraphs:
            if p.lines:
                pages.update(range(p.page, p.last_page + 1))
            elif p.page >= 0:
                pages.add(p.page)
        for pno in sorted(pending):
            if pno in pages:
                ch.footnotes.extend(pending.pop(pno))
    if pending and chapters:
        for pno in sorted(pending):
            chapters[-1].footnotes.extend(pending[pno])


def _number_and_anchor(chapters: list[Chapter], outline_only: bool) -> None:
    counter = 0
    for n, ch in enumerate(chapters, start=1):
        ch.file_name = f"ch{n:03d}.xhtml"
        ch.first_page = min((p.page for p in ch.paragraphs if p.page >= 0), default=0)
        ch.toc = []
        first_done = False
        for p in ch.paragraphs:
            if p.kind != "heading":
                continue
            counter += 1
            p.anchor = f"h{counter}"
            if outline_only and not p.in_toc:
                continue
            href = ch.file_name if not first_done else f"{ch.file_name}#{p.anchor}"
            first_done = True
            ch.toc.append(TocEntry(level=p.level, title=p.toc_title or p.text, href=href))
        if not ch.toc:
            ch.toc.append(TocEntry(level=ch.level, title=ch.title, href=ch.file_name))
