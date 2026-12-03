"""Stage 10: package the book as an EPUB 3 container (with EPUB 2 fallbacks)."""

from __future__ import annotations

import datetime as _dt
import zipfile
from pathlib import Path

from .html import RenderOptions, esc, render_chapter, render_cover, render_nav, render_ncx, stylesheet
from .model import Book, TocEntry

TOC_LABELS = {
    "es": "Índice",
    "en": "Contents",
    "fr": "Table des matières",
    "de": "Inhalt",
    "it": "Indice",
    "pt": "Índice",
    "ca": "Índex",
}


def _toc_entries(book: Book) -> list[TocEntry]:
    entries: list[TocEntry] = []
    for ch in book.chapters:
        entries.extend(ch.toc)
    if not entries and book.chapters:
        entries.append(TocEntry(1, book.title, book.chapters[0].file_name))
    return entries


def _opf(book: Book, manifest: list[tuple[str, str, str, str]], spine: list[str]) -> str:
    now = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lang = book.language or "und"
    meta = [
        f'<dc:identifier id="pub-id">{esc(book.identifier)}</dc:identifier>',
        f"<dc:title>{esc(book.title)}</dc:title>",
        f"<dc:language>{esc(lang)}</dc:language>",
        f'<meta property="dcterms:modified">{now}</meta>',
    ]
    if book.author:
        meta.append(f'<dc:creator id="creator">{esc(book.author)}</dc:creator>')
        meta.append('<meta refines="#creator" property="role" scheme="marc:relators">aut</meta>')
    if book.description:
        meta.append(f"<dc:description>{esc(book.description)}</dc:description>")
    if book.publisher:
        meta.append(f"<dc:publisher>{esc(book.publisher)}</dc:publisher>")
    if book.date:
        meta.append(f"<dc:date>{esc(book.date)}</dc:date>")
    if book.cover is not None:
        meta.append('<meta name="cover" content="cover-image"/>')
    items = []
    for item_id, href, media, props in manifest:
        p = f' properties="{props}"' if props else ""
        items.append(f'<item id="{item_id}" href="{esc(href)}" media-type="{media}"{p}/>')
    refs = [f'<itemref idref="{idref}"/>' for idref in spine]
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="pub-id" '
        f'xml:lang="{esc(lang)}" prefix="rendition: http://www.idpf.org/vocab/rendition/#">\n'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        + "\n".join(meta)
        + "\n</metadata>\n<manifest>\n"
        + "\n".join(items)
        + '\n</manifest>\n<spine toc="ncx">\n'
        + "\n".join(refs)
        + "\n</spine>\n</package>\n"
    )


CONTAINER_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
    "<rootfiles>\n"
    '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>\n'
    "</rootfiles>\n"
    "</container>\n"
)


def build_epub_files(book: Book, render: RenderOptions) -> dict[str, bytes]:
    """Return the mapping path -> bytes for every file in the container
    (except ``mimetype``, which the writer adds first)."""
    files: dict[str, bytes] = {}
    manifest: list[tuple[str, str, str, str]] = []
    spine: list[str] = []
    lang = book.language or "und"
    files["META-INF/container.xml"] = CONTAINER_XML.encode("utf-8")
    files["OEBPS/css/style.css"] = stylesheet(render.indent_style).encode("utf-8")
    manifest.append(("css", "css/style.css", "text/css", ""))
    manifest.append(("nav", "nav.xhtml", "application/xhtml+xml", "nav"))
    manifest.append(("ncx", "toc.ncx", "application/x-dtbncx+xml", ""))

    if book.cover is not None:
        data, media = book.cover
        ext = "jpg" if media == "image/jpeg" else "png"
        files[f"OEBPS/images/cover.{ext}"] = data
        manifest.append(("cover-image", f"images/cover.{ext}", media, "cover-image"))
        files["OEBPS/cover.xhtml"] = render_cover(book, f"images/cover.{ext}").encode("utf-8")
        manifest.append(("cover", "cover.xhtml", "application/xhtml+xml", ""))
        spine.append("cover")

    for n, ch in enumerate(book.chapters, start=1):
        item_id = f"ch{n:03d}"
        files[f"OEBPS/text/{ch.file_name}"] = render_chapter(ch, lang, render).encode("utf-8")
        manifest.append((item_id, f"text/{ch.file_name}", "application/xhtml+xml", ""))
        spine.append(item_id)

    for n, im in enumerate(book.images, start=1):
        files[f"OEBPS/images/{im.name}"] = im.data
        manifest.append((f"img{n:04d}", f"images/{im.name}", im.media_type, ""))

    entries = _toc_entries(book)
    label = TOC_LABELS.get(lang.split("-")[0], "Contents")
    files["OEBPS/nav.xhtml"] = render_nav(book, entries, label, book.cover is not None).encode("utf-8")
    files["OEBPS/toc.ncx"] = render_ncx(book, entries).encode("utf-8")
    files["OEBPS/content.opf"] = _opf(book, manifest, spine).encode("utf-8")
    return files


def write_epub(book: Book, out_path: str | Path, render: RenderOptions) -> Path:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    files = build_epub_files(book, render)
    tmp = out.with_suffix(out.suffix + ".part")
    with zipfile.ZipFile(tmp, "w") as zf:
        info = zipfile.ZipInfo("mimetype", date_time=(1980, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_STORED
        zf.writestr(info, b"application/epub+zip")
        for path, data in files.items():
            zf.writestr(path, data, compress_type=zipfile.ZIP_DEFLATED)
    tmp.replace(out)
    return out
