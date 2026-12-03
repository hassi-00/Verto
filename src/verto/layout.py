"""Stage 2: reading order and line geometry.

PyMuPDF hands us text *fragments* in content-stream order.  This module:

* splits every page into regions (columns / full-width bands) with a small
  recursive XY-cut, so two-column layouts read column by column;
* rebuilds visual text rows from fragments that share a baseline (justified
  text, drop caps and superscripts are routinely split by PDF producers);
* places images in the flow as pseudo-lines;
* measures each region's left/right text edges, which the paragraph stage
  uses to recognise first-line indents and ragged last lines.
"""

from __future__ import annotations

import logging
from collections import Counter

from .model import ImageRef, Line, PageData

log = logging.getLogger(__name__)

MIN_GAP_PT = 8.0  # narrowest plausible column gutter


def layout_page(page: PageData, body_size: float) -> None:
    """Reorder ``page.lines`` into reading order and annotate regions.

    Mutates the page in place.  Image references become pseudo-lines with
    ``kind == "image"`` so later stages see them in their natural position.
    """
    lines = [ln for ln in page.lines if ln.kind == "text"]
    dropcaps, lines = _split_dropcaps(lines, body_size)
    items: list[Line] = lines + [_image_line(im, page.index) for im in page.images]
    if not items:
        page.lines = []
        return

    groups = _order_region(items, 0)
    ordered: list[Line] = []
    region_id = 0
    for group in groups:
        rows = _build_rows(group, body_size)
        if not rows:
            continue
        for row in rows:
            row.region = region_id
        _measure_columns(rows, body_size)
        ordered.extend(rows)
        region_id += 1
    _attach_dropcaps(ordered, dropcaps)
    page.lines = ordered


# ----------------------------------------------------------------- XY-cut


def _order_region(items: list[Line], depth: int) -> list[list[Line]]:
    """Recursively split items into reading-order groups (leaf regions)."""
    if len(items) < 4 or depth > 3:
        return [_ysorted(items)]
    gap = _find_column_gap(items)
    if gap is None:
        return [_ysorted(items)]
    gx0, gx1 = gap
    left, right, spanning = [], [], []
    for ln in items:
        if ln.x1 <= gx0 + 1.0:
            left.append(ln)
        elif ln.x0 >= gx1 - 1.0:
            right.append(ln)
        else:
            spanning.append(ln)
    min_side = max(2, int(0.1 * len(items)))
    if len(left) < min_side or len(right) < min_side or len(spanning) > 0.3 * len(items):
        return [_ysorted(items)]
    if not spanning:
        return _order_region(left, depth + 1) + _order_region(right, depth + 1)

    # Full-width lines split the region into horizontal bands.
    bands: list[tuple[bool, list[Line]]] = []  # (is_spanning, lines)
    for ln in _ysorted(items):
        is_span = ln in spanning
        if bands and bands[-1][0] == is_span:
            bands[-1][1].append(ln)
        else:
            bands.append((is_span, [ln]))
    groups: list[list[Line]] = []
    for is_span, band in bands:
        if is_span:
            groups.append(band)
        else:
            groups.extend(_order_region(band, depth + 1))
    return groups


def _ysorted(items: list[Line]) -> list[Line]:
    return sorted(items, key=lambda ln: (round(ln.y0, 1), ln.x0))


def _find_column_gap(items: list[Line]) -> tuple[float, float] | None:
    text = [ln for ln in items if ln.kind == "text"]
    if len(text) < 4:
        return None
    x_min = min(ln.x0 for ln in text)
    x_max = max(ln.x1 for ln in text)
    width = x_max - x_min
    if width < 120:
        return None
    n = int(width) + 2
    cover = [0] * n
    for ln in text:
        a = max(0, int(ln.x0 - x_min))
        b = min(n - 1, int(ln.x1 - x_min) + 1)
        for x in range(a, b):
            cover[x] += 1
    thresh = max(1, int(0.08 * len(text)))
    runs: list[tuple[int, int]] = []
    start = None
    for x in range(n):
        if cover[x] <= thresh:
            if start is None:
                start = x
        elif start is not None:
            runs.append((start, x))
            start = None
    if start is not None:
        runs.append((start, n))
    min_gap = max(MIN_GAP_PT, 0.012 * width)
    best = None
    centre = width / 2
    for a, b in runs:
        if b - a < min_gap:
            continue
        if a <= 0.12 * width or b >= 0.88 * width:  # touching the edges: margins, not gutters
            continue
        mid = (a + b) / 2
        score = abs(mid - centre)
        if best is None or score < best[0]:
            best = (score, x_min + a, x_min + b)
    if best is None:
        return None
    return (best[1], best[2])


# ------------------------------------------------------------------- rows


def _build_rows(items: list[Line], body_size: float) -> list[Line]:
    """Merge fragments that sit on the same visual row; keep images apart."""
    texts = [ln for ln in items if ln.kind == "text"]
    images = [ln for ln in items if ln.kind == "image"]
    texts.sort(key=lambda ln: ((ln.y0 + ln.y1) / 2, ln.x0))
    rows: list[Line] = []
    refs: list[tuple[float, float]] = []  # reference (y0, y1) per row from its dominant fragment
    for ln in texts:
        y0, y1 = ln.y0, ln.y1
        h = max(y1 - y0, 0.1)
        target = -1
        for i in range(len(rows) - 1, -1, -1):
            ry0, ry1 = refs[i]
            if ry0 - h > y0:  # rows are in y order; stop once we are far above
                break
            overlap = min(y1, ry1) - max(y0, ry0)
            if overlap >= 0.5 * min(h, ry1 - ry0):
                target = i
                break
        if target < 0:
            rows.append(Line(spans=list(ln.spans), page=ln.page))
            refs.append((y0, y1))
        else:
            row = rows[target]
            row.spans.extend(ln.spans)
            if ln.nchars > sum(len(s.text.strip()) for s in rows[target].spans) - ln.nchars:
                refs[target] = (y0, y1)
    for row in rows:
        row.spans.sort(key=lambda s: s.bbox[0])
    out = rows + images
    out.sort(key=lambda ln: (round(ln.y0, 1), ln.x0))
    return out


def _measure_columns(rows: list[Line], body_size: float) -> None:
    text = [r for r in rows if r.kind == "text"]
    if not text:
        for r in rows:
            r.col_left, r.col_right = r.x0, r.x1
        return
    long_rows = [r for r in text if r.nchars >= 8] or text
    c: Counter[float] = Counter(round(r.x0 / 2) * 2 for r in long_rows)
    top = c.most_common(1)[0][1]
    candidates = [x for x, k in c.items() if k >= max(1, 0.2 * top)]
    left = min(candidates)
    # refine: the true edge is the smallest x0 within the chosen 2pt bin
    near = [r.x0 for r in long_rows if abs(r.x0 - left) <= 2.5]
    left = min(near) if near else left
    # right edge: the x where most lines end (justified text) when that is a
    # clear winner, otherwise the 95th percentile
    rc: Counter[float] = Counter(round(r.x1) for r in long_rows)
    rx, rk = rc.most_common(1)[0]
    if rk >= max(3, 0.3 * len(long_rows)):
        near = [r.x1 for r in long_rows if abs(r.x1 - rx) <= 1.0]
        right = max(near) if near else float(rx)
    else:
        rights = sorted(r.x1 for r in long_rows)
        idx = min(len(rights) - 1, int(0.95 * (len(rights) - 1) + 0.5))
        right = rights[idx]
    for r in rows:
        r.col_left = left
        r.col_right = max(right, left + 1.0)


# -------------------------------------------------------------- drop caps


def _split_dropcaps(lines: list[Line], body_size: float) -> tuple[list[Line], list[Line]]:
    caps, rest = [], []
    for ln in lines:
        t = ln.text
        if len(t) == 1 and t.isalpha() and ln.size >= 1.8 * body_size and len(ln.spans) == 1:
            caps.append(ln)
        else:
            rest.append(ln)
    return caps, rest


def _attach_dropcaps(rows: list[Line], caps: list[Line]) -> None:
    for cap in caps:
        best = None
        for row in rows:
            if row.kind != "text" or row.x0 < cap.x1 - 2.0:
                continue
            if row.x0 - cap.x1 > 3 * cap.size:
                continue
            dy = abs(row.y0 - cap.y0)
            if best is None or dy < best[0]:
                best = (dy, row)
        if best is None or best[0] > cap.height:
            # nowhere sensible to attach: keep it as its own row
            rows.append(cap)
            rows.sort(key=lambda ln: (round(ln.y0, 1), ln.x0))
            continue
        row = best[1]
        first = row.spans[0]
        letter = cap.spans[0]
        # Carry the letter at body size so the row keeps its style statistics.
        row.spans.insert(
            0,
            type(letter)(
                text=letter.text,
                font=first.font,
                size=first.size,
                flags=first.flags,
                bbox=(cap.x0, first.bbox[1], first.bbox[0], first.bbox[3]),
                origin=(cap.x0, first.origin[1]),
                color=letter.color,
            ),
        )
        row.dropcap = True


# ---------------------------------------------------------------- images


def _image_line(im: ImageRef, page: int) -> Line:
    return Line(spans=[], page=page, kind="image", image=im)
