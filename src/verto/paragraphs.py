"""Stage 4: turn lines back into paragraphs.

A PDF only knows about lines.  We decide where paragraphs start from the
typography (vertical gaps, first-line indents, ragged last lines, font
changes) and glue the lines back together, undoing end-of-line hyphenation
with the help of a vocabulary built from the book itself.
"""

from __future__ import annotations

import logging
import re
from collections import Counter

from .analyze import DocStats
from .model import Line, PageData, Paragraph, Run, Style

log = logging.getLogger(__name__)

HYPHEN_CHARS = "-­‐‑"
_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*(?:-[^\W\d_]+(?:['’][^\W\d_]+)*)*")
_LAST_WORD = re.compile(r"([^\W\d_]+(?:['’][^\W\d_]+)*)$")
_FIRST_WORD = re.compile(r"^\s*([^\W\d_]+)")
_LIST_START = re.compile(r"^\s*(?:[•·▪◦‣‒–—*]|\(?\d{1,3}[.)]|[a-zA-Z][.)]|[ivxIVX]{1,6}[.)])\s+")
_SENTENCE_END = re.compile(r"[.!?…»”\"')\]]\s*$")
_SCENE_BREAK = re.compile(r"^[\s*·•—–\-~#_⁂❦✻◆◇□■●○]{1,12}$")
_SPACE_BEFORE_PUNCT = re.compile(r" +([,.;:!?])(?=\s|$)")
_MULTI_SPACE = re.compile(r"[ \t]{2,}")


# ------------------------------------------------------------ vocabulary


def build_vocab(pages: list[PageData]) -> Counter[str]:
    """Count the words that appear whole (not split at a line end)."""
    vocab: Counter[str] = Counter()
    for page in pages:
        for ln in page.lines:
            if ln.kind != "text" or ln.role not in ("body", "footnote"):
                continue
            text = ln.text
            words = _WORD.findall(text)
            if not words:
                continue
            if ln.ends_with_hyphen:
                stripped = text.rstrip().rstrip(HYPHEN_CHARS)
                if stripped.endswith(words[-1]):
                    words = words[:-1]
            for w in words:
                vocab[w.lower()] += 1
    return vocab


def decide_hyphen(prev_text: str, next_text: str, vocab: Counter[str]) -> str:
    """Return ``"join"`` (drop the hyphen) or ``"keep"`` for a line-end hyphen."""
    stripped = prev_text.rstrip()
    if not stripped:
        return "keep"
    hy = stripped[-1]
    if hy == "­":  # soft hyphen: always a break opportunity, never a real hyphen
        return "join"
    head = stripped[:-1]
    m = _LAST_WORD.search(head)
    n = _FIRST_WORD.match(next_text)
    if not m or not n:
        return "keep"
    a, b = m.group(1), n.group(1)
    if b[0].isupper():
        return "keep"  # Jean-Paul, Coca-Cola, Saint-Exupéry
    al, bl = a.lower(), b.lower()
    joined = vocab.get(al + bl, 0)
    hyphenated = vocab.get(al + "-" + bl, 0)
    if joined > hyphenated:
        return "join"
    if hyphenated > joined:
        return "keep"
    return "join"


# ----------------------------------------------------------- paragraphs


def is_centered(ln: Line, indent: float = 0.0) -> bool:
    """A line that sits symmetrically inside its column.

    ``indent`` is the document's first-line indent: a long line starting
    exactly there is an indented first line, however symmetric it looks."""
    if ln.kind != "text":
        return False
    size = max(ln.size, 1.0)
    left = ln.x0 - ln.col_left
    right = ln.col_right - ln.x1
    if left < 1.5 * size or right < 1.5 * size:
        return False
    if ln.width > 0.85 * ln.col_width:
        return False
    if indent > 0 and abs(left - indent) <= 1.5 and ln.width > 0.5 * ln.col_width:
        return False
    return abs(left - right) <= max(0.8 * size, 0.03 * ln.col_width)


def _pitch_for(prev: Line, cur: Line, st: DocStats) -> float:
    if abs(cur.size - st.body_size) <= 0.6 and abs(prev.size - st.body_size) <= 0.6:
        return st.pitch
    return max(cur.size, prev.size) * 1.15


def starts_new_paragraph(prev: Line, cur: Line, st: DocStats) -> bool:
    em = st.em
    if prev.kind != "text" or cur.kind != "text":
        return True
    same_region = prev.page == cur.page and prev.region == cur.region
    if same_region:
        gap = cur.baseline - prev.baseline
        pitch = _pitch_for(prev, cur, st)
        if gap > 1.45 * pitch:
            return True
        if gap < 0.3 * pitch:
            return True
    # font size change (headings, captions, notes)
    if abs(cur.size - prev.size) > max(0.6, 0.08 * max(cur.size, prev.size)):
        return True
    # weight change on short lines (headings, labels)
    if prev.bold != cur.bold and (prev.nchars <= 80 or cur.nchars <= 80):
        return True
    pc, cc = is_centered(prev, st.indent), is_centered(cur, st.indent)
    if pc != cc:
        return True
    if pc and cc and cur.size <= st.body_size + 0.6:
        return True  # centred body-size lines: verse, epigraphs, one per line
    # first-line indent
    d = cur.indent - prev.indent
    if d > 0.5 * em:
        if prev.dropcap:
            return False
        if _LIST_START.match(prev.text) and d <= 3.5 * em:
            return False  # hanging indent of a list item
        return True
    # ragged last line
    short_by = prev.col_right - prev.x1
    if st.justified:
        if short_by > 1.2 * em:
            return True
    else:
        if short_by > 0.25 * prev.col_width and _SENTENCE_END.search(prev.text) and _starts_upper(cur.text):
            return True
    return False


def _starts_upper(text: str) -> bool:
    t = text.lstrip(" \"'«“‘(—–-¡¿")
    return bool(t) and (t[0].isupper() or t[0].isdigit())


def body_stream(pages: list[PageData]) -> list[Line]:
    out: list[Line] = []
    for page in pages:
        for ln in page.lines:
            if ln.kind == "image" or ln.role == "body":
                out.append(ln)
    return out


def build_paragraphs(stream: list[Line], st: DocStats, vocab: Counter[str], page_heights: dict[int, float]) -> list[Paragraph]:
    paras: list[Paragraph] = []
    cur: Paragraph | None = None
    prev: Line | None = None
    for ln in stream:
        if ln.kind == "image":
            if cur is not None:
                paras.append(cur)
                cur = None
            paras.append(Paragraph(kind="image", image=ln.image, lines=[]))
            prev = ln
            continue
        if cur is None or prev is None or starts_new_paragraph(prev, ln, st):
            if cur is not None:
                paras.append(cur)
            cur = Paragraph(lines=[ln])
        else:
            cur.lines.append(ln)
        prev = ln
    if cur is not None:
        paras.append(cur)

    last_text: Paragraph | None = None
    for p in paras:
        if p.kind == "image":
            continue
        _finalize(p, vocab)
        p.centered = all(is_centered(ln, st.indent) for ln in p.lines)
        first = p.lines[0]
        p.noindent = st.indent > 0 and first.indent < 0.5 * st.em
        if last_text is not None and last_text.lines and last_text.lines[-1].page == first.page and last_text.lines[-1].region == first.region:
            p.gap_before = first.baseline - last_text.lines[-1].baseline
        else:
            p.gap_before = None
            h = page_heights.get(first.page, 0.0)
            p.opener = h > 0 and first.y0 > 0.28 * h and _is_first_on_page(p, paras)
        if _SCENE_BREAK.match(p.text) and any(ch.strip() for ch in p.text):
            p.kind = "scene"
        last_text = p
    return [p for p in paras if p.kind == "image" or p.text]


def _is_first_on_page(p: Paragraph, paras: list[Paragraph]) -> bool:
    page = p.page
    for q in paras:
        if q is p:
            return True
        if q.kind != "image" and q.lines and q.lines[-1].page == page:
            return False
    return True


def _finalize(p: Paragraph, vocab: Counter[str]) -> None:
    runs: list[Run] = []
    for i, ln in enumerate(p.lines):
        pieces = [(t, s) for t, s in ln.iter_pieces() if t]
        if not pieces:
            continue
        if i > 0 and runs:
            prev_text = runs[-1].text
            stripped = prev_text.rstrip()
            if stripped and stripped[-1] in HYPHEN_CHARS and len(stripped) > 1:
                decision = decide_hyphen(stripped, pieces[0][0], vocab)
                if decision == "join":
                    runs[-1].text = stripped[:-1]
                else:
                    runs[-1].text = stripped
            elif not prev_text.endswith(" ") and not pieces[0][0].startswith(" "):
                runs.append(Run(" ", runs[-1].style))
        for text, style in pieces:
            runs.append(Run(text, style))
    p.runs = _tidy_runs(runs)


def _tidy_runs(runs: list[Run]) -> list[Run]:
    merged: list[Run] = []
    for r in runs:
        if not r.text:
            continue
        if merged and merged[-1].style.key() == r.style.key():
            merged[-1].text += r.text
        else:
            merged.append(Run(r.text, Style(*r.style.key())))
    # spaces at the edges of a styled run belong outside the <i>/<b>
    split: list[Run] = []
    for r in merged:
        if r.style.plain:
            split.append(r)
            continue
        core = r.text.strip(" ")
        if r.text.startswith(" "):
            split.append(Run(" ", Style()))
        if core:
            split.append(Run(core, r.style))
        if r.text.endswith(" ") and core:
            split.append(Run(" ", Style()))
    out: list[Run] = []
    for r in split:
        if out and out[-1].style.key() == r.style.key():
            out[-1].text += r.text
        else:
            out.append(Run(r.text, Style(*r.style.key())))
    for r in out:
        r.text = _MULTI_SPACE.sub(" ", r.text)
        r.text = _SPACE_BEFORE_PUNCT.sub(r"\1", r.text)
    if out:
        out[0].text = out[0].text.lstrip()
        out[-1].text = out[-1].text.rstrip()
    return [r for r in out if r.text]
