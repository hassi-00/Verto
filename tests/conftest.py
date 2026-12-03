from __future__ import annotations

import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from pdfgen import Built, BookSpec, build_book, default_spec  # noqa: E402

XHTML = "{http://www.w3.org/1999/xhtml}"


@dataclass
class ChapterDoc:
    file: str
    title: str
    headings: list[str]
    paras: list[str]
    classes: list[str]
    images: list[str]
    footnotes: list[str] = field(default_factory=list)
    xml: str = ""


def read_epub(path: Path) -> dict:
    """Parse an EPUB into a small dict the tests can reason about."""
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        opf = ET.fromstring(zf.read("OEBPS/content.opf"))
        ns = {"opf": "http://www.idpf.org/2007/opf", "dc": "http://purl.org/dc/elements/1.1/"}
        meta = {
            "title": opf.findtext("opf:metadata/dc:title", namespaces=ns),
            "author": opf.findtext("opf:metadata/dc:creator", namespaces=ns),
            "language": opf.findtext("opf:metadata/dc:language", namespaces=ns),
            "identifier": opf.findtext("opf:metadata/dc:identifier", namespaces=ns),
        }
        manifest = {it.get("id"): it.get("href") for it in opf.find("opf:manifest", ns)}
        spine = [ref.get("idref") for ref in opf.find("opf:spine", ns)]
        chapters: list[ChapterDoc] = []
        for idref in spine:
            href = manifest[idref]
            if not href.startswith("text/"):
                continue
            raw = zf.read("OEBPS/" + href).decode("utf-8")
            root = ET.fromstring(raw)
            title = root.findtext(f"{XHTML}head/{XHTML}title") or ""
            body = root.find(f"{XHTML}body")
            headings, paras, classes, images, notes = [], [], [], [], []
            for el in body.iter():
                tag = el.tag.replace(XHTML, "")
                text = " ".join("".join(el.itertext()).split())
                if tag in ("h1", "h2", "h3", "h4"):
                    headings.append(text)
                elif tag == "p":
                    cls = el.get("class", "")
                    if cls == "footnote":
                        notes.append(text)
                    else:
                        paras.append(text)
                        classes.append(cls)
                elif tag == "img":
                    images.append(el.get("src"))
            chapters.append(ChapterDoc(href, title, headings, paras, classes, images, notes, raw))
        nav = zf.read("OEBPS/nav.xhtml").decode("utf-8")
        nav_root = ET.fromstring(nav)
        toc_nav = [n for n in nav_root.iter(f"{XHTML}nav") if n.get("{http://www.idpf.org/2007/ops}type") == "toc"]
        assert len(toc_nav) == 1
        toc = [" ".join("".join(a.itertext()).split()) for a in toc_nav[0].iter(f"{XHTML}a")]
        return {"names": names, "meta": meta, "manifest": manifest, "spine": spine, "chapters": chapters, "toc": toc, "nav": nav}


@pytest.fixture(scope="session")
def book(tmp_path_factory) -> Built:
    path = tmp_path_factory.mktemp("book") / "niebla.pdf"
    return build_book(default_spec(), path)


@pytest.fixture(scope="session")
def build(tmp_path_factory):
    def _build(spec: BookSpec, name: str = "book.pdf") -> Built:
        path = tmp_path_factory.mktemp("pdf") / name
        return build_book(spec, path)

    return _build
