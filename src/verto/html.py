"""Stage 9: XHTML rendering for chapters, the navigation document and CSS."""

from __future__ import annotations

from xml.sax.saxutils import escape

from .model import Book, Chapter, Paragraph, Run, TocEntry

XHTML_NS = "http://www.w3.org/1999/xhtml"
EPUB_NS = "http://www.idpf.org/2007/ops"


def esc(text: str) -> str:
    return escape(text, {'"': "&quot;"})


class RenderOptions:
    def __init__(self, use_italic: bool = True, use_bold: bool = True, indent_style: bool = True) -> None:
        self.use_italic = use_italic
        self.use_bold = use_bold
        self.indent_style = indent_style


def inline_html(runs: list[Run], opts: RenderOptions, in_heading: bool = False) -> str:
    parts: list[str] = []
    for r in runs:
        text = esc(r.text)
        if not text:
            continue
        st = r.style
        if st.superscript and r.text.strip():
            text = f"<sup>{text.strip()}</sup>" if not r.text.startswith(" ") else f" <sup>{text.strip()}</sup>"
            if r.text.endswith(" "):
                text += " "
        if st.mono and r.text.strip():
            text = f"<code>{text}</code>"
        if st.italic and opts.use_italic and r.text.strip():
            text = f"<i>{text}</i>"
        if st.bold and opts.use_bold and not in_heading and r.text.strip():
            text = f"<b>{text}</b>"
        parts.append(text)
    return "".join(parts)


def paragraph_html(p: Paragraph, opts: RenderOptions) -> str:
    kind = p.kind
    if kind == "heading":
        level = max(1, min(p.level, 4))
        id_attr = f' id="{p.anchor}"' if p.anchor else ""
        out = [f"<h{level}{id_attr}>{inline_html(p.runs, opts, in_heading=True)}</h{level}>"]
        for sub in p.subtitles:
            out.append(f'<p class="subtitle">{inline_html(sub.runs, opts, in_heading=True)}</p>')
        return "\n".join(out)
    if kind == "subtitle":
        return f'<p class="subtitle">{inline_html(p.runs, opts, in_heading=True)}</p>'
    if kind == "image" and p.image is not None and p.image.name:
        return f'<div class="figure"><img src="../images/{p.image.name}" alt=""/></div>'
    if kind == "scene":
        return f'<p class="scene">{esc(p.text)}</p>'
    if kind == "caption":
        return f'<p class="caption">{inline_html(p.runs, opts)}</p>'
    if kind == "footnote":
        return f'<p class="footnote">{inline_html(p.runs, opts)}</p>'
    cls = ""
    if p.centered:
        cls = ' class="center"'
    elif p.noindent and opts.indent_style:
        cls = ' class="noindent"'
    return f"<p{cls}>{inline_html(p.runs, opts)}</p>"


def _document(title: str, lang: str, body: str, css_href: str, body_class: str = "") -> str:
    lang_attr = f' xml:lang="{esc(lang)}" lang="{esc(lang)}"' if lang and lang != "und" else ""
    cls = f' class="{body_class}"' if body_class else ""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<!DOCTYPE html>\n"
        f'<html xmlns="{XHTML_NS}" xmlns:epub="{EPUB_NS}"{lang_attr}>\n'
        "<head>\n"
        '<meta charset="utf-8"/>\n'
        f"<title>{esc(title or 'Untitled')}</title>\n"
        f'<link rel="stylesheet" type="text/css" href="{css_href}"/>\n'
        "</head>\n"
        f"<body{cls}>\n{body}\n</body>\n</html>\n"
    )


def render_chapter(ch: Chapter, lang: str, opts: RenderOptions) -> str:
    parts: list[str] = ['<section epub:type="chapter">']
    prev_kind = ""
    for p in ch.paragraphs:
        if p.kind == "p" and prev_kind in ("heading", "image", "scene", "subtitle"):
            p.noindent = True
        parts.append(paragraph_html(p, opts))
        prev_kind = p.kind
    if ch.footnotes:
        parts.append('<section class="footnotes">')
        for fn in ch.footnotes:
            fn.kind = "footnote"
            parts.append(paragraph_html(fn, opts))
        parts.append("</section>")
    parts.append("</section>")
    return _document(ch.title, lang, "\n".join(parts), "../css/style.css")


def render_cover(book: Book, image_href: str) -> str:
    body = f'<section epub:type="cover"><img class="cover" src="{esc(image_href)}" alt="{esc(book.title)}"/></section>'
    return _document(book.title, book.language, body, "css/style.css", body_class="cover")


def _toc_tree(entries: list[TocEntry]) -> list[tuple[TocEntry, list]]:
    """Nest a flat list of (level, ...) entries into a tree."""
    root: list[tuple[TocEntry, list]] = []
    stack: list[tuple[int, list]] = [(0, root)]
    for e in entries:
        while len(stack) > 1 and stack[-1][0] >= e.level:
            stack.pop()
        node: tuple[TocEntry, list] = (e, [])
        stack[-1][1].append(node)
        stack.append((e.level, node[1]))
    return root


def _nav_list(nodes: list[tuple[TocEntry, list]], prefix: str, depth: int) -> str:
    pad = "  " * depth
    out = [f"{pad}<ol>"]
    for entry, children in nodes:
        title = esc(" ".join(entry.title.split()) or "Untitled")
        out.append(f'{pad}  <li><a href="{prefix}{esc(entry.href)}">{title}</a>')
        if children:
            out.append(_nav_list(children, prefix, depth + 2))
        out.append(f"{pad}  </li>")
    out.append(f"{pad}</ol>")
    return "\n".join(out)


def render_nav(book: Book, entries: list[TocEntry], toc_label: str, has_cover: bool) -> str:
    tree = _toc_tree(entries)
    body = [
        '<nav epub:type="toc" id="toc">',
        f"<h1>{esc(toc_label)}</h1>",
        _nav_list(tree, "text/", 0),
        "</nav>",
        '<nav epub:type="landmarks" hidden="hidden">',
        "<ol>",
    ]
    if has_cover:
        body.append('<li><a epub:type="cover" href="cover.xhtml">Cover</a></li>')
    body.append('<li><a epub:type="toc" href="nav.xhtml">Table of contents</a></li>')
    if book.chapters:
        body.append(f'<li><a epub:type="bodymatter" href="text/{esc(book.chapters[0].file_name)}">Start</a></li>')
    body.extend(["</ol>", "</nav>"])
    return _document(toc_label, book.language, "\n".join(body), "css/style.css")


def _ncx_points(nodes: list[tuple[TocEntry, list]], counter: list[int], depth: int) -> str:
    pad = "  " * depth
    out: list[str] = []
    for entry, children in nodes:
        counter[0] += 1
        n = counter[0]
        title = esc(" ".join(entry.title.split()) or "Untitled")
        out.append(f'{pad}<navPoint id="np{n}" playOrder="{n}">')
        out.append(f"{pad}  <navLabel><text>{title}</text></navLabel>")
        out.append(f'{pad}  <content src="text/{esc(entry.href)}"/>')
        if children:
            out.append(_ncx_points(children, counter, depth + 1))
        out.append(f"{pad}</navPoint>")
    return "\n".join(out)


def render_ncx(book: Book, entries: list[TocEntry]) -> str:
    tree = _toc_tree(entries)
    depth = max((e.level for e in entries), default=1)
    counter = [0]
    points = _ncx_points(tree, counter, 1)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
        "<head>\n"
        f'<meta name="dtb:uid" content="{esc(book.identifier)}"/>\n'
        f'<meta name="dtb:depth" content="{depth}"/>\n'
        '<meta name="dtb:totalPageCount" content="0"/>\n'
        '<meta name="dtb:maxPageNumber" content="0"/>\n'
        "</head>\n"
        f"<docTitle><text>{esc(book.title)}</text></docTitle>\n"
        f"<navMap>\n{points}\n</navMap>\n"
        "</ncx>\n"
    )


def stylesheet(indent_style: bool) -> str:
    para = (
        "p { margin: 0; text-indent: 1.3em; text-align: justify; }\n"
        "p.noindent { text-indent: 0; }\n"
        if indent_style
        else "p { margin: 0 0 0.9em 0; text-indent: 0; text-align: justify; }\n"
    )
    return (
        "html, body { margin: 0; padding: 0; }\n"
        "body { line-height: 1.4; }\n"
        "h1, h2, h3, h4 { font-weight: bold; line-height: 1.25; page-break-after: avoid; margin: 1.6em 0 0.8em 0; }\n"
        "h1 { font-size: 1.6em; text-align: center; margin-top: 2.5em; }\n"
        "h2 { font-size: 1.35em; text-align: center; margin-top: 2em; }\n"
        "h3 { font-size: 1.15em; }\n"
        "h4 { font-size: 1em; }\n"
        + para
        + "h1 + p, h2 + p, h3 + p, h4 + p, p.subtitle + p, p.scene + p, div.figure + p { text-indent: 0; }\n"
        "p.center { text-indent: 0; text-align: center; }\n"
        "p.subtitle { text-indent: 0; text-align: center; font-style: italic; margin: -0.4em 0 1.2em 0; }\n"
        "p.scene { text-indent: 0; text-align: center; margin: 1em 0; }\n"
        "p.caption { text-indent: 0; text-align: center; font-size: 0.9em; margin: 0.3em 0 1em 0; }\n"
        "div.figure { text-align: center; margin: 1em 0; page-break-inside: avoid; }\n"
        "div.figure img { max-width: 100%; height: auto; }\n"
        "section.footnotes { margin-top: 2em; border-top: 1px solid #999; padding-top: 0.5em; font-size: 0.85em; }\n"
        "section.footnotes p { text-indent: 0; margin: 0 0 0.4em 0; text-align: left; }\n"
        "sup { font-size: 0.75em; line-height: 0; vertical-align: super; }\n"
        "code { font-family: monospace; font-size: 0.9em; }\n"
        "body.cover { text-align: center; margin: 0; padding: 0; }\n"
        "img.cover { max-width: 100%; max-height: 100%; }\n"
        "nav ol { list-style-type: none; padding-left: 1em; }\n"
    )
