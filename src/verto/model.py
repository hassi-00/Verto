"""Data model shared by every stage of the conversion pipeline.

The pipeline is: PDF -> Span/Line (geometry + style) -> Paragraph (logical text)
-> Chapter -> Book -> EPUB.  Everything before ``Paragraph`` still carries page
coordinates; everything after it is pure document structure.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterator

BBox = tuple[float, float, float, float]

# PyMuPDF span flag bits
FLAG_SUPERSCRIPT = 1
FLAG_ITALIC = 2
FLAG_SERIF = 4
FLAG_MONO = 8
FLAG_BOLD = 16

_BOLD_RE = re.compile(r"bold|black|heavy|semibold|demibold|extrabold|ultrabold|\bbd\b", re.I)
_ITALIC_RE = re.compile(
    r"italic|oblique|slanted|cursiva|(?:^|[-,_ ]|bold|semibold|black|heavy|light|medium|regular|roman)it(?:alic)?$",
    re.I,
)
_HYPHENS = "-­‐‑"
_SUP_TEXT = re.compile(r"^(?:\d{1,3}|[*†‡§¶]{1,3}|[a-z])$")


def font_is_bold(name: str) -> bool:
    return bool(_BOLD_RE.search(name))


def font_is_italic(name: str) -> bool:
    return bool(_ITALIC_RE.search(name))


@dataclass(slots=True)
class Style:
    bold: bool = False
    italic: bool = False
    superscript: bool = False
    mono: bool = False

    def key(self) -> tuple[bool, bool, bool, bool]:
        return (self.bold, self.italic, self.superscript, self.mono)

    @property
    def plain(self) -> bool:
        return not (self.bold or self.italic or self.superscript or self.mono)


@dataclass(slots=True)
class Span:
    text: str
    font: str
    size: float
    flags: int
    bbox: BBox
    origin: tuple[float, float]
    color: int = 0

    @property
    def bold(self) -> bool:
        return bool(self.flags & FLAG_BOLD) or font_is_bold(self.font)

    @property
    def italic(self) -> bool:
        return bool(self.flags & FLAG_ITALIC) or font_is_italic(self.font)

    @property
    def superscript(self) -> bool:
        return bool(self.flags & FLAG_SUPERSCRIPT)

    @property
    def mono(self) -> bool:
        return bool(self.flags & FLAG_MONO)

    @property
    def x0(self) -> float:
        return self.bbox[0]

    @property
    def x1(self) -> float:
        return self.bbox[2]

    def style(self) -> Style:
        return Style(self.bold, self.italic, self.superscript, self.mono)


@dataclass
class Line:
    """A line of text on a page (possibly rebuilt from several fragments)."""

    spans: list[Span]
    page: int
    kind: str = "text"  # text | image
    role: str = "body"  # body | header | footer | pagenum | footnote | dropped
    region: int = 0  # reading-order region (page column) the line belongs to
    col_left: float = 0.0
    col_right: float = 0.0
    image: ImageRef | None = None
    dropcap: bool = False

    # ------------------------------------------------------------ geometry
    @property
    def bbox(self) -> BBox:
        if self.image is not None and not self.spans:
            return self.image.bbox
        x0 = min(s.bbox[0] for s in self.spans)
        y0 = min(s.bbox[1] for s in self.spans)
        x1 = max(s.bbox[2] for s in self.spans)
        y1 = max(s.bbox[3] for s in self.spans)
        return (x0, y0, x1, y1)

    @property
    def x0(self) -> float:
        return self.bbox[0]

    @property
    def y0(self) -> float:
        return self.bbox[1]

    @property
    def x1(self) -> float:
        return self.bbox[2]

    @property
    def y1(self) -> float:
        return self.bbox[3]

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    @property
    def baseline(self) -> float:
        if not self.spans:
            return self.y1
        # baseline of the span with most characters is the most reliable one
        best = max(self.spans, key=lambda s: len(s.text))
        return best.origin[1]

    @property
    def col_width(self) -> float:
        return max(self.col_right - self.col_left, 1.0)

    @property
    def indent(self) -> float:
        """Distance from the column's left edge."""
        return self.x0 - self.col_left

    # ---------------------------------------------------------------- style
    @property
    def nchars(self) -> int:
        return sum(len(s.text.strip()) for s in self.spans)

    @property
    def size(self) -> float:
        """Character-weighted dominant font size."""
        if not self.spans:
            return 0.0
        c: Counter[float] = Counter()
        for s in self.spans:
            c[round(s.size * 2) / 2] += max(len(s.text.strip()), 1)
        return c.most_common(1)[0][0]

    @property
    def font(self) -> str:
        if not self.spans:
            return ""
        c: Counter[str] = Counter()
        for s in self.spans:
            c[s.font] += max(len(s.text.strip()), 1)
        return c.most_common(1)[0][0]

    def _majority(self, attr: str) -> bool:
        yes = no = 0
        for s in self.spans:
            n = len(s.text.strip())
            if not n:
                continue
            if getattr(s, attr):
                yes += n
            else:
                no += n
        return yes > no

    @property
    def bold(self) -> bool:
        return self._majority("bold")

    @property
    def italic(self) -> bool:
        return self._majority("italic")

    # ----------------------------------------------------------------- text
    def iter_pieces(self) -> Iterator[tuple[str, Style]]:
        """Yield (text, style) pieces, inserting spaces between spans when the
        geometry says there was a gap.  Small raised digits/symbols become
        superscripts even when the PDF did not flag them."""
        prev: Span | None = None
        line_size = self.size
        baseline = self.baseline
        for s in self.spans:
            text = s.text
            if not text:
                continue
            if prev is not None:
                gap = s.bbox[0] - prev.bbox[2]
                need_space = (
                    gap >= 0.12 * min(s.size, prev.size)
                    and not prev.text.endswith(" ")
                    and not text.startswith(" ")
                )
                if need_space:
                    yield (" ", prev.style())
            style = s.style()
            if (
                not style.superscript
                and line_size > 0
                and s.size <= 0.72 * line_size
                and s.origin[1] < baseline - 0.15 * line_size
                and _SUP_TEXT.match(text.strip() or "x")
            ):
                style.superscript = True
            yield (text, style)
            prev = s

    @property
    def text(self) -> str:
        return "".join(t for t, _ in self.iter_pieces()).strip()

    @property
    def ends_with_hyphen(self) -> bool:
        t = self.text
        return bool(t) and t[-1] in _HYPHENS


@dataclass
class ImageRef:
    page: int
    bbox: BBox
    xref: int
    data: bytes = b""
    ext: str = "png"
    width: int = 0
    height: int = 0
    name: str = ""  # file name inside the EPUB once assigned

    @property
    def media_type(self) -> str:
        return {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "gif": "image/gif"}.get(
            self.ext.lower(), "application/octet-stream"
        )


@dataclass
class PageData:
    index: int
    width: float
    height: float
    lines: list[Line]
    images: list[ImageRef] = field(default_factory=list)
    rotation: int = 0

    @property
    def text_lines(self) -> list[Line]:
        return [ln for ln in self.lines if ln.kind == "text"]


@dataclass(slots=True)
class Run:
    text: str
    style: Style


@dataclass
class Paragraph:
    lines: list[Line] = field(default_factory=list)
    runs: list[Run] = field(default_factory=list)
    kind: str = "p"  # p | heading | image | scene | caption | footnote | subtitle
    level: int = 0  # heading level (1..4)
    centered: bool = False
    image: ImageRef | None = None
    anchor: str = ""  # html id for headings
    in_toc: bool = False
    toc_title: str = ""
    subtitles: list[Paragraph] = field(default_factory=list)
    noindent: bool = False
    gap_before: float | None = None  # baseline distance to previous paragraph, same region
    opener: bool = False  # first paragraph on a page with a large top margin

    @property
    def text(self) -> str:
        if self.runs:
            return "".join(r.text for r in self.runs).strip()
        return " ".join(ln.text for ln in self.lines).strip()

    @property
    def page(self) -> int:
        if self.lines:
            return self.lines[0].page
        if self.image is not None:
            return self.image.page
        return -1

    @property
    def last_page(self) -> int:
        if self.lines:
            return self.lines[-1].page
        return self.page

    @property
    def nlines(self) -> int:
        return len(self.lines)

    @property
    def nchars(self) -> int:
        return len(self.text)

    @property
    def size(self) -> float:
        if not self.lines:
            return 0.0
        c: Counter[float] = Counter()
        for ln in self.lines:
            c[ln.size] += max(ln.nchars, 1)
        return c.most_common(1)[0][0]

    @property
    def bold(self) -> bool:
        yes = sum(ln.nchars for ln in self.lines if ln.bold)
        no = sum(ln.nchars for ln in self.lines if not ln.bold)
        return yes > no

    @property
    def italic(self) -> bool:
        yes = sum(ln.nchars for ln in self.lines if ln.italic)
        no = sum(ln.nchars for ln in self.lines if not ln.italic)
        return yes > no

    @property
    def region(self) -> tuple[int, int]:
        if self.lines:
            return (self.lines[0].page, self.lines[0].region)
        return (self.page, -1)


@dataclass
class TocEntry:
    level: int
    title: str
    href: str


@dataclass
class Chapter:
    title: str
    level: int
    paragraphs: list[Paragraph] = field(default_factory=list)
    footnotes: list[Paragraph] = field(default_factory=list)
    file_name: str = ""
    toc: list[TocEntry] = field(default_factory=list)
    first_page: int = 0

    @property
    def word_count(self) -> int:
        return sum(len(p.text.split()) for p in self.paragraphs)


@dataclass
class Book:
    title: str
    language: str
    identifier: str
    author: str | None = None
    chapters: list[Chapter] = field(default_factory=list)
    images: list[ImageRef] = field(default_factory=list)
    cover: tuple[bytes, str] | None = None  # (bytes, media type)
    warnings: list[str] = field(default_factory=list)
    description: str | None = None
    publisher: str | None = None
    date: str | None = None
