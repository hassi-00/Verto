"""Build realistic PDF "books" for the tests with PyMuPDF.

The generator lays text out the way a typesetter would: justified lines,
first-line indents, end-of-line hyphenation, running headers and page
numbers, chapter opener pages, italics, images with captions, footnotes,
optional two-column layout, outline and metadata.  Every decision is
recorded so the tests can compare the converter's output with the
original paragraphs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

FONTS = {(False, False): "tiro", (True, False): "tiit", (False, True): "tibo", (True, True): "tibi"}
_FONT_CACHE: dict[str, pymupdf.Font] = {}


def text_width(text: str, fontname: str, fontsize: float) -> float:
    """Width of text as insert_text will render it (get_text_length under-
    estimates accented characters for the base-14 fonts)."""
    font = _FONT_CACHE.get(fontname)
    if font is None:
        font = _FONT_CACHE[fontname] = pymupdf.Font(fontname)
    return font.text_length(text, fontsize=fontsize)


def _parse_markup(text: str) -> list[tuple[str, bool, bool]]:
    """'*italic* and **bold**' -> [(word, italic, bold), ...]"""
    tokens: list[tuple[str, bool, bool]] = []
    for seg in re.split(r"(\*\*.+?\*\*|\*.+?\*)", text):
        if not seg:
            continue
        italic = bold = False
        if seg.startswith("**") and seg.endswith("**"):
            bold = True
            seg = seg[2:-2]
        elif seg.startswith("*") and seg.endswith("*"):
            italic = True
            seg = seg[1:-1]
        for word in seg.split():
            tokens.append((word, italic, bold))
    # glue punctuation that followed a styled segment back onto the previous word
    merged: list[tuple[str, bool, bool]] = []
    for tok in tokens:
        word = tok[0]
        if merged and word and all(ch in ",.;:!?»)" for ch in word):
            w, i, b = merged[-1]
            merged[-1] = (w + word, i, b)
        else:
            merged.append(tok)
    return merged


def plain(text: str) -> str:
    return " ".join(w for w, _, _ in _parse_markup(text))


@dataclass
class BookSpec:
    title: str = "La ciudad de niebla"
    author: str = "Autora Inventada"
    chapters: list[tuple[str, list[str]]] = field(default_factory=list)
    header: str | None = "LA CIUDAD DE NIEBLA"
    page_numbers: bool = True
    justified: bool = True
    indent: float = 18.0
    hyphenate: bool = True
    outline: bool = False
    metadata: bool = True
    title_page: bool = False
    images: dict[tuple[int, int], tuple[int, int]] = field(default_factory=dict)  # (chapter, after para) -> (w, h) px
    captions: dict[tuple[int, int], str] = field(default_factory=dict)
    footnotes: dict[tuple[int, int], str] = field(default_factory=dict)  # (chapter, para) -> note text
    columns: int = 1
    font_size: float = 11.0
    leading: float = 14.0
    heading_size: float = 18.0
    page_w: float = 432.0
    page_h: float = 648.0
    margin_left: float = 54.0
    margin_right: float = 54.0
    margin_top: float = 66.0
    margin_bottom: float = 66.0
    gutter: float = 18.0


@dataclass
class Built:
    path: Path
    pages: int
    chapter_pages: list[int]  # 1-based page where each chapter starts
    expected: list[tuple[str, list[str]]]  # (heading, plain paragraphs)
    hyphen_breaks: list[tuple[str, str]]  # (head-with-hyphen, tail) actually produced


class _Writer:
    def __init__(self, spec: BookSpec) -> None:
        self.spec = spec
        self.doc = pymupdf.open()
        self.page: pymupdf.Page | None = None
        self.page_no = 0
        self.col = 0
        self.y = 0.0
        self.top_y = spec.margin_top + spec.font_size
        self.bottom = spec.page_h - spec.margin_bottom
        self.hyphen_breaks: list[tuple[str, str]] = []
        self.note_counter = 0

    # ------------------------------------------------------------ geometry
    @property
    def colw(self) -> float:
        s = self.spec
        return (s.page_w - s.margin_left - s.margin_right - s.gutter * (s.columns - 1)) / s.columns

    def col_x0(self) -> float:
        return self.spec.margin_left + self.col * (self.colw + self.spec.gutter)

    def width(self, text: str, italic: bool, bold: bool, size: float | None = None) -> float:
        return text_width(text, FONTS[(italic, bold)], size or self.spec.font_size)

    # --------------------------------------------------------------- pages
    def new_page(self, furniture: bool = True) -> None:
        s = self.spec
        self.page = self.doc.new_page(width=s.page_w, height=s.page_h)
        self.page_no += 1
        self.col = 0
        self.top_y = s.margin_top + s.font_size
        self.bottom = s.page_h - s.margin_bottom
        self.y = self.top_y
        if furniture:
            if s.header:
                w = text_width(s.header, "helv", 8)
                self.page.insert_text(((s.page_w - w) / 2, s.margin_top - 28), s.header, fontsize=8, fontname="helv")
            if s.page_numbers:
                num = str(self.page_no)
                w = text_width(num, "tiro", 9)
                self.page.insert_text(((s.page_w - w) / 2, s.page_h - s.margin_bottom + 30), num, fontsize=9, fontname="tiro")

    def ensure_space(self, height: float) -> None:
        if self.page is None:
            self.new_page()
        if self.y + height - self.spec.font_size > self.bottom:
            if self.col < self.spec.columns - 1:
                self.col += 1
                self.y = self.top_y
            else:
                self.new_page()

    # ------------------------------------------------------------ headings
    def chapter_heading(self, text: str) -> None:
        s = self.spec
        self.new_page()
        y = s.margin_top + 110
        w = text_width(text, "tibo", s.heading_size)
        self.page.insert_text(((s.page_w - w) / 2, y), text, fontsize=s.heading_size, fontname="tibo")
        self.top_y = y + 36 + s.font_size
        self.y = self.top_y

    def title_page(self) -> None:
        s = self.spec
        self.new_page(furniture=False)
        w = text_width(s.title, "tibo", 28)
        self.page.insert_text(((s.page_w - w) / 2, 240), s.title, fontsize=28, fontname="tibo")
        w = text_width(s.author, "tiro", 14)
        self.page.insert_text(((s.page_w - w) / 2, 290), s.author, fontsize=14, fontname="tiro")

    # ----------------------------------------------------------- paragraphs
    def split_word(self, word: str, italic: bool, bold: bool, room: float) -> tuple[str, str] | None:
        # break after a real hyphen first (keeps the hyphen at the line end)
        inner = [m.start() for m in re.finditer(r"-", word) if 2 <= m.start() <= len(word) - 3]
        for k in reversed(inner):
            head, tail = word[: k + 1], word[k + 1 :]
            if self.width(head, italic, bold) <= room:
                return head, tail
        letters = re.match(r"^([^\W\d_]+)", word)
        if not letters or len(letters.group(1)) < 7:
            return None
        n = len(letters.group(1))
        for p in range(n - 3, 2, -1):
            head, tail = word[:p] + "-", word[p:]
            if self.width(head, italic, bold) <= room:
                self.hyphen_breaks.append((head, tail))
                return head, tail
        return None

    def break_lines(self, tokens: list[tuple[str, bool, bool]], first_indent: float):
        lines: list[tuple[list[tuple[str, bool, bool]], bool]] = []
        cur: list[tuple[str, bool, bool]] = []
        cur_w = 0.0
        avail = self.colw - first_indent
        space_w = self.width(" ", False, False)
        toks = list(tokens)
        i = 0
        while i < len(toks):
            word, italic, bold = toks[i]
            w = self.width(word, italic, bold)
            needed = w if not cur else cur_w + space_w + w
            if needed <= avail:
                cur.append((word, italic, bold))
                cur_w = needed
                i += 1
                continue
            room = avail - (cur_w + space_w if cur else 0.0)
            if self.spec.hyphenate:
                split = self.split_word(word, italic, bold, room)
                if split:
                    head, tail = split
                    cur.append((head, italic, bold))
                    lines.append((cur, False))
                    cur, cur_w, avail = [], 0.0, self.colw
                    toks[i] = (tail, italic, bold)
                    continue
            if not cur:
                cur.append((word, italic, bold))
                i += 1
            lines.append((cur, False))
            cur, cur_w, avail = [], 0.0, self.colw
        if cur:
            lines.append((cur, True))
        elif lines:
            lines[-1] = (lines[-1][0], True)
        return lines

    def draw_line(self, tokens, x: float, avail: float, justify: bool, marker: str | None = None) -> None:
        s = self.spec
        widths = [self.width(w, i, b) for w, i, b in tokens]
        space = self.width(" ", False, False)
        if justify and len(tokens) > 1:
            space = (avail - sum(widths)) / (len(tokens) - 1)
        for (word, italic, bold), w in zip(tokens, widths):
            self.page.insert_text((x, self.y), word, fontsize=s.font_size, fontname=FONTS[(italic, bold)])
            x += w + space
        if marker:
            self.page.insert_text((x - space + 1, self.y - 4), marker, fontsize=7, fontname="tiro")

    def paragraph(self, text: str, first_indent: bool, footnote: str | None = None) -> None:
        s = self.spec
        tokens = _parse_markup(text)
        indent = s.indent if first_indent else 0.0
        lines = self.break_lines(tokens, indent)
        marker = None
        if footnote:
            self.note_counter += 1
            marker = str(self.note_counter)
            self.reserve_footnote(marker, footnote)
        for i, (toks, is_last) in enumerate(lines):
            self.ensure_space(s.leading)
            x = self.col_x0() + (indent if i == 0 else 0.0)
            avail = self.colw - (indent if i == 0 else 0.0)
            self.draw_line(toks, x, avail, s.justified and not is_last, marker if is_last else None)
            self.y += s.leading

    def reserve_footnote(self, marker: str, text: str) -> None:
        s = self.spec
        self.ensure_space(s.leading * 4)
        size = 8.5
        lead = 10.5
        # lay the note out at the bottom of the current page, single column width
        avail = s.page_w - s.margin_left - s.margin_right - 10
        words = text.split()
        lines: list[str] = []
        cur = ""
        for w in words:
            cand = (cur + " " + w).strip()
            if text_width(cand, "tiro", size) <= avail:
                cur = cand
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        self.bottom -= lead * len(lines) + 12
        y = self.bottom + 14
        for n, ln in enumerate(lines):
            if n == 0:
                self.page.insert_text((s.margin_left, y - 3), marker, fontsize=6, fontname="tiro")
                self.page.insert_text((s.margin_left + 8, y), ln, fontsize=size, fontname="tiro")
            else:
                self.page.insert_text((s.margin_left + 8, y), ln, fontsize=size, fontname="tiro")
            y += lead

    # -------------------------------------------------------------- images
    def image(self, w: int, h: int, caption: str | None, seed: int) -> None:
        s = self.spec
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, w, h), False)
        pix.clear_with(230)
        pix.set_rect(pymupdf.IRect(w // 6, h // 6, w - w // 6, h - h // 6), ((seed * 70) % 255, (seed * 130) % 255, 90))
        w_pt, h_pt = w * 0.5, h * 0.5
        self.ensure_space(h_pt + s.leading * 2)
        x0 = self.col_x0() + (self.colw - w_pt) / 2
        y0 = self.y - s.font_size + 4
        self.page.insert_image(pymupdf.Rect(x0, y0, x0 + w_pt, y0 + h_pt), pixmap=pix)
        self.y = y0 + h_pt + s.leading
        if caption:
            cw = text_width(caption, "tiit", 9)
            self.page.insert_text((self.col_x0() + (self.colw - cw) / 2, self.y - 2), caption, fontsize=9, fontname="tiit")
            self.y += s.leading


def build_book(spec: BookSpec, path: Path) -> Built:
    w = _Writer(spec)
    expected: list[tuple[str, list[str]]] = []
    chapter_pages: list[int] = []
    seed = 1
    if spec.title_page:
        w.title_page()
    for ci, (heading, paragraphs) in enumerate(spec.chapters):
        w.chapter_heading(heading)
        chapter_pages.append(w.page_no)
        plain_paras: list[str] = []
        for pi, text in enumerate(paragraphs):
            w.paragraph(text, first_indent=pi > 0, footnote=spec.footnotes.get((ci, pi)))
            plain_paras.append(plain(text))
            if (ci, pi) in spec.images:
                iw, ih = spec.images[(ci, pi)]
                w.image(iw, ih, spec.captions.get((ci, pi)), seed)
                seed += 1
        expected.append((heading, plain_paras))
    if spec.outline:
        w.doc.set_toc([[1, heading, page] for (heading, _), page in zip(spec.chapters, chapter_pages)])
    if spec.metadata:
        w.doc.set_metadata({"title": spec.title, "author": spec.author})
    w.doc.save(str(path))
    pages = w.doc.page_count
    w.doc.close()
    return Built(path=path, pages=pages, chapter_pages=chapter_pages, expected=expected, hyphen_breaks=w.hyphen_breaks)


# ------------------------------------------------------------- sample text

PARAGRAPHS = [
    "La niebla llegó a la ciudad una madrugada de noviembre y ya no quiso marcharse. Al principio nadie le dio "
    "importancia: los vecinos salían a trabajar con el cuello del abrigo levantado, los tranvías circulaban con las "
    "luces encendidas a mediodía y los niños jugaban a perderse en las esquinas. Pero la niebla era paciente, "
    "extraordinariamente paciente, y fue ocupando las calles una a una, como quien recorre una casa apagando las "
    "lámparas.",
    "Marina trabajaba en la biblioteca municipal, un edificio de ladrillo con ventanas altas que daban a la plaza. "
    "Desde su mesa veía desaparecer la fuente, después los bancos, después las farolas. Le gustaba pensar que la "
    "ciudad se estaba guardando a sí misma en un cajón, *despacio*, para que nadie la encontrara. Era una idea "
    "absurda, desde luego, pero las ideas absurdas eran las únicas que la consolaban últimamente.",
    "Su abuelo había escrito novelas de ciencia-ficción que nadie leía ya. Las guardaba en una estantería del fondo, "
    "junto a los atlas, y de vez en cuando abría una al azar para comprobar que seguían diciendo lo mismo. En una de "
    "ellas, una ciudad entera decidía olvidarse de su nombre; Marina sospechaba incomprensiblemente que aquello "
    "estaba ocurriendo ahora, fuera de las páginas, con una lentitud desafortunadamente real.",
    "«No es niebla», dijo el hombre del paraguas negro la primera vez que entró en la biblioteca. «Es memoria. "
    "Demasiada memoria para una ciudad tan pequeña». Marina le selló el carné sin levantar la vista. Había aprendido "
    "que las responsabilidades de una bibliotecaria incluyen escuchar a los visitantes sin creerles, al menos no "
    "antes de la hora del almuerzo.",
    "Aquella tarde la fuente reapareció durante exactamente once minutos. Marina lo anotó en un cuaderno que compró "
    "para la ocasión, con tapas azules y hojas cuadriculadas, y debajo escribió una sola palabra: **todavía**. No "
    "sabía por qué. A veces las palabras se le adelantaban y tenía que esperar a que el resto de ella las alcanzara.",
    "El invierno fue largo y silencioso. La ciencia-ficción del abuelo, releída a la luz de un flexo, parecía ahora "
    "un manual de instrucciones. Marina subrayó frases enteras, hizo listas, dibujó mapas de las calles que todavía "
    "podían verse desde la ventana. La niebla, mientras tanto, seguía con su trabajo, meticulosa e indiferente, "
    "como una funcionaria que no espera que nadie le dé las gracias.",
    "Cuando por fin llegó la primavera, la ciudad había cambiado de forma. No era peor ni mejor: era otra. Los "
    "tranvías seguían rutas que ningún mapa recogía, la plaza tenía ahora tres fuentes y la biblioteca, *su* "
    "biblioteca, había ganado una planta entera de libros que nadie recordaba haber comprado. Marina subió las "
    "escaleras con el cuaderno azul bajo el brazo y empezó a catalogar.",
    "El hombre del paraguas volvió en mayo. Dejó sobre el mostrador un libro sin título, con las páginas en blanco, "
    "y le pidió que lo registrara a su nombre. «¿Y qué nombre es ese?», preguntó Marina. Él sonrió como quien ha "
    "esperado mucho tiempo esa pregunta exacta. «El que usted quiera darme. En esta ciudad los nombres se prestan, "
    "no se tienen».",
]


def default_spec(**overrides) -> BookSpec:
    chapters = [
        ("Capítulo 1", PARAGRAPHS[:3]),
        ("Capítulo 2", PARAGRAPHS[3:6]),
        ("Capítulo 3", PARAGRAPHS[6:] + PARAGRAPHS[:2]),
    ]
    spec = BookSpec(chapters=chapters)
    for k, v in overrides.items():
        setattr(spec, k, v)
    return spec
