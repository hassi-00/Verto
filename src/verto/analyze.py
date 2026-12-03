"""Stage 3: document-wide statistics and page furniture.

Before any paragraph can be rebuilt we need to know what "normal" looks like
for this particular PDF: the body font size, the line pitch, whether the text
is justified, how big a first-line indent is, and which lines are running
headers, footers, page numbers or footnotes rather than body text.
"""

from __future__ import annotations

import logging
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .model import Line, PageData

log = logging.getLogger(__name__)


@dataclass
class DocStats:
    body_size: float = 11.0
    body_font: str = ""
    pitch: float = 13.0
    justified: bool = False
    indent: float = 0.0  # typical first-line indent, 0 if the book does not indent
    page_width: float = 0.0
    page_height: float = 0.0
    npages: int = 0
    bold_fraction: float = 0.0
    italic_fraction: float = 0.0
    running_lines: list[tuple[str, int]] = field(default_factory=list)  # (text sample, page count)
    footnote_lines: int = 0

    @property
    def em(self) -> float:
        return self.body_size


# --------------------------------------------------------------- fonts


def font_stats(pages: list[PageData]) -> tuple[float, str, float, float]:
    """Return (body size, body font, bold fraction, italic fraction)."""
    sizes: Counter[float] = Counter()
    fonts: Counter[str] = Counter()
    bold = italic = total = 0
    for page in pages:
        for ln in page.text_lines:
            for s in ln.spans:
                n = len(s.text.strip())
                if not n:
                    continue
                sizes[round(s.size * 2) / 2] += n
                total += n
                if s.bold:
                    bold += n
                if s.italic:
                    italic += n
    if not sizes:
        return 11.0, "", 0.0, 0.0
    body_size = sizes.most_common(1)[0][0]
    for page in pages:
        for ln in page.text_lines:
            for s in ln.spans:
                if abs(s.size - body_size) <= 0.5:
                    fonts[s.font] += len(s.text.strip())
    body_font = fonts.most_common(1)[0][0] if fonts else ""
    return body_size, body_font, bold / max(total, 1), italic / max(total, 1)


def compute_stats(pages: list[PageData]) -> DocStats:
    """Compute the document statistics.  Call after ``layout_page``."""
    st = DocStats()
    st.npages = len(pages)
    st.body_size, st.body_font, st.bold_fraction, st.italic_fraction = font_stats(pages)
    if pages:
        st.page_width = Counter(round(p.width) for p in pages).most_common(1)[0][0]
        st.page_height = Counter(round(p.height) for p in pages).most_common(1)[0][0]

    gaps: list[float] = []
    right_hits = right_total = 0
    indents: list[float] = []
    for page in pages:
        rows = [ln for ln in page.lines if ln.kind == "text" and ln.role == "body"]
        for prev, cur in zip(rows, rows[1:]):
            if prev.region != cur.region:
                continue
            if abs(prev.size - st.body_size) > 0.6 or abs(cur.size - st.body_size) > 0.6:
                continue
            gap = cur.baseline - prev.baseline
            if 0.8 * st.body_size <= gap <= 3.0 * st.body_size:
                gaps.append(gap)
            # justification: a body line that is followed by another line of the
            # same paragraph-ish block should end at the right edge if justified
            if prev.nchars >= 20 and gap <= 1.8 * st.body_size:
                right_total += 1
                if prev.col_right - prev.x1 <= 1.5:
                    right_hits += 1
        for ln in rows:
            if abs(ln.size - st.body_size) <= 0.6 and ln.nchars >= 8:
                ind = ln.indent
                if 0.5 * st.body_size <= ind <= 6 * st.body_size:
                    indents.append(ind)
    st.pitch = statistics.median(gaps) if gaps else round(st.body_size * 1.2, 2)
    st.justified = right_total >= 10 and right_hits / right_total >= 0.6
    if indents:
        n_lines = sum(1 for p in pages for ln in p.lines if ln.kind == "text" and ln.role == "body")
        if len(indents) >= max(3, 0.04 * n_lines):
            st.indent = statistics.median(indents)
    return st


# ----------------------------------------------------- headers / footers

_ROMAN = re.compile(r"^(?=[ivxlcdm]+$)m{0,4}(cm|cd|d?c{0,3})(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})$", re.I)
_PAGE_NUMBER = re.compile(
    r"^\s*(?:(?:p[áa]g(?:ina|\.)?|page|seite|p\.?)\s*)?[\[\(\-–—]?\s*\d{1,4}\s*[\]\)\-–—]?\s*(?:(?:of|de|/|\\)\s*\d{1,4})?\s*$",
    re.I,
)
_NUM_TOKEN = re.compile(r"\d+")
_NON_ALNUM_EDGE = re.compile(r"^[\W_]+|[\W_]+$")


def _normalize_key(text: str) -> str:
    t = _NON_ALNUM_EDGE.sub("", text.lower())
    t = _NUM_TOKEN.sub("#", t)
    tokens = []
    for tok in t.split():
        if _ROMAN.match(tok):
            tok = "#"
        tokens.append(tok)
    return " ".join(tokens)


def is_page_number(text: str) -> bool:
    t = text.strip()
    if not t:
        return False
    if _PAGE_NUMBER.match(t):
        return True
    core = _NON_ALNUM_EDGE.sub("", t.lower())
    return bool(core) and bool(_ROMAN.match(core)) and len(core) <= 7


def mark_running_lines(pages: list[PageData], st: DocStats) -> None:
    """Flag running headers, footers and page numbers (``line.role``)."""
    npages = len(pages)
    if npages == 0:
        return
    threshold = 3 if npages >= 6 else 2
    band = 0.18

    # Pass 1: gather candidates per page
    candidates: dict[int, list[tuple[Line, str, str]]] = defaultdict(list)
    counts: Counter[tuple[str, str]] = Counter()
    seen: set[tuple[int, str, str]] = set()
    for page in pages:
        rows = [ln for ln in page.lines if ln.kind == "text"]
        if not rows:
            continue
        top_limit = page.height * band
        bottom_limit = page.height * (1 - band)
        by_y = sorted(rows, key=lambda ln: ln.y0)
        # up to three rows from the top / bottom, while they stay inside the band
        for ln in by_y[:3]:
            if ln.y1 <= top_limit and ln.nchars <= 90:
                key = _normalize_key(ln.text)
                if key:
                    candidates[page.index].append((ln, key, "top"))
        for ln in reversed(by_y[-3:]):
            if ln.y0 >= bottom_limit and ln.nchars <= 90:
                key = _normalize_key(ln.text)
                if key:
                    candidates[page.index].append((ln, key, "bottom"))
    for pno, items in candidates.items():
        for _, key, where in items:
            if (pno, key, where) not in seen:
                seen.add((pno, key, where))
                counts[(key, where)] += 1

    # Pass 2: decide
    samples: dict[tuple[str, str], str] = {}
    for page in pages:
        rows = [ln for ln in page.lines if ln.kind == "text"]
        for ln, key, where in candidates.get(page.index, []):
            repeated = counts[(key, where)] >= threshold
            numeric = is_page_number(ln.text)
            if not (repeated or numeric):
                continue
            if not numeric and not _isolated(ln, rows, st):
                continue
            ln.role = "pagenum" if numeric and len(key) <= 3 else ("header" if where == "top" else "footer")
            samples.setdefault((key, where), ln.text)
    st.running_lines = [(samples[k], c) for k, c in counts.most_common() if k in samples]


def _isolated(ln: Line, rows: list[Line], st: DocStats) -> bool:
    """A running line is separated from the body by a gap or is tiny."""
    if ln.size < st.body_size - 0.6:
        return True
    nearest = None
    for r in rows:
        if r is ln:
            continue
        if r.y0 >= ln.y1 - 1:  # below
            d = r.y0 - ln.y1
        elif r.y1 <= ln.y0 + 1:  # above
            d = ln.y0 - r.y1
        else:
            continue
        if nearest is None or d < nearest:
            nearest = d
    if nearest is None:
        return True
    return nearest >= 0.6 * st.pitch


# ----------------------------------------------------------- footnotes

_FOOTNOTE_START = re.compile(r"^\s*(?:\(?\d{1,3}[\)\.]?|[*†‡§¶]+|[a-z][\)\.])\s*\S")


def mark_footnotes(pages: list[PageData], st: DocStats) -> None:
    small = st.body_size * 0.88
    total = 0
    for page in pages:
        rows = [ln for ln in page.lines if ln.kind == "text" and ln.role == "body"]
        if len(rows) < 3:
            continue
        body_rows = [r for r in rows if r.size >= st.body_size - 0.6]
        if not body_rows:
            continue
        last_body_y = max(r.y1 for r in body_rows)
        cands = [r for r in rows if r.size <= small and r.y0 >= last_body_y - 1]
        if not cands or len(cands) > 0.4 * len(rows):
            continue
        cands.sort(key=lambda r: r.y0)
        first = cands[0]
        starts_like_note = bool(_FOOTNOTE_START.match(first.text)) or (
            first.spans and first.spans[0].superscript
        )
        if not starts_like_note:
            continue
        for r in cands:
            r.role = "footnote"
            total += 1
    st.footnote_lines = total
