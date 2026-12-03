"""Stage 5: headings, levels and the PDF outline.

Two sources of structure, used together:

* the PDF outline (bookmarks), when the file has one: it is the author's own
  table of contents, so it wins;
* typography: short paragraphs that are larger, bolder, centred, numbered
  like a chapter, or sitting alone at the top of an opener page.
"""

from __future__ import annotations

import difflib
import logging
import re

from .analyze import DocStats
from .model import Paragraph, Run, Style

log = logging.getLogger(__name__)

CHAPTER_RE = re.compile(
    r"^\s*(?:"
    r"cap[ií]tulo|chapter|chapitre|kapitel|capitolo|cap[ií]tol|"
    r"parte|part|partie|teil|"
    r"libro|book|livre|buch|"
    r"secci[oó]n|section|"
    r"pr[oó]logo|prologue|prolog|ep[ií]logo|epilogue|epilog|"
    r"introducci[oó]n|introduction|einleitung|introduzione|"
    r"ap[eé]ndice|appendix|anexo|annexe|"
    r"agradecimientos|acknowledg(?:e)?ments|"
    r"pref(?:acio|ace)|nota del autor|author'?s note|"
    r"[ivxlc]{1,8}|\d{1,3}"
    r")\b[\s.:\-–—]*(?:[ivxlc]{1,8}|\d{1,3})?\b[\s.:\-–—]*",
    re.I,
)
_NUMBER_ONLY = re.compile(r"^\s*(?:\d{1,3}|[IVXLC]{1,8})\s*[.:]?\s*$")
_ENDS_PUNCT = re.compile(r"[,;:]\s*$")
_ENDS_PERIOD = re.compile(r"[.]\s*$")


def _letters(text: str) -> str:
    return "".join(ch for ch in text if ch.isalnum())


def detect_headings(paras: list[Paragraph], st: DocStats) -> None:
    """Mark heading paragraphs in place (``kind="heading"``, level by size)."""
    body = st.body_size or 1.0
    for i, p in enumerate(paras):
        if p.kind != "p":
            continue
        nxt = paras[i + 1] if i + 1 < len(paras) else None
        next_same_page = nxt is not None and nxt.page == p.page
        text = p.text
        if not text or p.nlines > 3 or len(text) > 140 or not _letters(text):
            continue
        ratio = p.size / body
        big = ratio >= 1.15
        huge = ratio >= 1.35
        boldish = p.bold and ratio >= 0.95
        chapterish = bool(CHAPTER_RE.match(text)) and len(text) <= 90
        number_only = bool(_NUMBER_ONLY.match(text))
        caps = text.isupper() and len(_letters(text)) >= 3
        gap_ok = p.gap_before is None or p.gap_before >= 1.3 * st.pitch
        ends_period = bool(_ENDS_PERIOD.search(text)) and not number_only and not chapterish
        ends_punct = bool(_ENDS_PUNCT.search(text))
        words = len(text.split())

        heading = False
        if huge and not ends_punct:
            heading = True
        elif big and not ends_period and not ends_punct:
            heading = True
        elif boldish and gap_ok and not ends_period and not ends_punct and words <= 14:
            heading = True
        elif chapterish and (gap_ok or p.centered or p.bold or big or p.opener) and words <= 12:
            heading = True
        elif number_only and (p.opener or big or (p.centered and next_same_page)):
            heading = True  # a lone number followed by text on the same page: a chapter number
        elif caps and p.centered and gap_ok and words <= 12:
            heading = True
        elif p.opener and (p.centered or big or p.bold) and not ends_period and words <= 12:
            heading = True
        if heading:
            p.kind = "heading"
    _assign_levels(paras)
    _merge_subtitles(paras, st)


def _assign_levels(paras: list[Paragraph]) -> None:
    heads = [p for p in paras if p.kind == "heading"]
    if not heads:
        return
    sizes = sorted({round(p.size * 2) / 2 for p in heads}, reverse=True)
    buckets: list[float] = []
    for s in sizes:
        if buckets and abs(buckets[-1] - s) <= 0.6:
            continue
        buckets.append(s)
    for p in heads:
        s = round(p.size * 2) / 2
        level = len(buckets)
        for i, b in enumerate(buckets):
            if s >= b - 0.6:
                level = i + 1
                break
        p.level = max(1, min(level, 4))


def _merge_subtitles(paras: list[Paragraph], st: DocStats) -> None:
    """A heading directly followed by another heading-like paragraph (e.g.
    'Capítulo 3' / 'La tormenta') keeps the second one as its subtitle."""
    i = 0
    while i < len(paras) - 1:
        p, q = paras[i], paras[i + 1]
        if (
            p.kind == "heading"
            and q.kind == "heading"
            and q.level >= p.level
            and q.region == p.region
            and q.gap_before is not None
            and q.gap_before <= 3.0 * max(st.pitch, p.size)
            and len(p.subtitles) < 2
        ):
            q.kind = "subtitle"
            p.subtitles.append(q)
            del paras[i + 1]
            continue
        i += 1
    for p in paras:
        if p.kind == "heading":
            p.toc_title = toc_title(p)


def toc_title(p: Paragraph) -> str:
    title = " ".join(p.text.split())
    if p.subtitles:
        sub = " ".join(" ".join(s.text.split()) for s in p.subtitles)
        if CHAPTER_RE.match(title) or _NUMBER_ONLY.match(title):
            sep = " " if title.rstrip().endswith((".", ":", "—", "–", "-")) else ". "
            title = f"{title.rstrip()}{sep}{sub}"
        elif len(title) < 60:
            title = f"{title}: {sub}"
    return title


# --------------------------------------------------------------- outline


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def apply_outline(paras: list[Paragraph], outline: list[tuple[int, str, int]]) -> int:
    """Use the PDF bookmarks as the authoritative heading structure.

    ``outline`` entries are ``(level, title, page_index)`` with a 0-based page.
    Typography-only headings are kept as headings but demoted below the
    outline and left out of the TOC.  Returns the number of outline entries
    that were matched to a paragraph or inserted.
    """
    if not outline:
        return 0
    by_page: dict[int, list[int]] = {}
    for idx, p in enumerate(paras):
        by_page.setdefault(p.page, []).append(idx)
    max_level = max(level for level, _, _ in outline)
    for p in paras:
        if p.kind == "heading":
            p.level = min(4, max_level + 1)
            p.in_toc = False

    used: set[int] = set()
    inserts: list[tuple[int, Paragraph]] = []
    matched = 0
    for level, title, pno in outline:
        title = " ".join(title.split())
        if not title:
            continue
        target = _norm(title)
        best: tuple[float, int] | None = None
        for look in (pno, pno + 1):
            for idx in by_page.get(look, []):
                if idx in used:
                    continue
                p = paras[idx]
                if p.kind == "image" or p.nlines > 4:
                    continue
                cand = _norm(p.text)
                if not cand:
                    continue
                if cand == target:
                    score = 1.0
                elif (cand.startswith(target) or target.startswith(cand)) and min(len(cand), len(target)) >= 3:
                    score = 0.9
                else:
                    score = difflib.SequenceMatcher(None, cand, target).ratio()
                if score >= 0.8 and (best is None or score > best[0]):
                    best = (score, idx)
            if best is not None:
                break
        if best is not None:
            idx = best[1]
            used.add(idx)
            p = paras[idx]
            p.kind = "heading"
            p.level = max(1, min(level, 4))
            p.in_toc = True
            p.toc_title = title
            matched += 1
        else:
            first = by_page.get(pno)
            anchor_idx = first[0] if first else len(paras)
            synthetic = Paragraph(kind="heading", level=max(1, min(level, 4)), in_toc=True, toc_title=title)
            synthetic.runs = [Run(title, Style())]
            inserts.append((anchor_idx, synthetic))
            matched += 1
    for anchor_idx, synthetic in sorted(inserts, key=lambda t: t[0], reverse=True):
        paras.insert(anchor_idx, synthetic)
    return matched
