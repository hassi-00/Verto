"""The container itself: what EPUBCheck would complain about first."""

from __future__ import annotations

import zipfile
from xml.etree import ElementTree as ET

from verto import ConversionOptions, convert
from verto.validate import verify_structure


def test_container_layout(book, tmp_path):
    result = convert(book.path, tmp_path / "out.epub", ConversionOptions())
    assert verify_structure(result.output) == []
    with zipfile.ZipFile(result.output) as zf:
        names = zf.namelist()
        assert names[0] == "mimetype"
        info = zf.getinfo("mimetype")
        assert info.compress_type == zipfile.ZIP_STORED
        assert zf.read("mimetype") == b"application/epub+zip"
        assert "META-INF/container.xml" in names
        assert "OEBPS/content.opf" in names
        assert "OEBPS/nav.xhtml" in names
        assert "OEBPS/toc.ncx" in names
        # every xml-ish file is well-formed
        for name in names:
            if name.endswith((".xhtml", ".opf", ".ncx", ".xml")):
                ET.fromstring(zf.read(name))
        opf = ET.fromstring(zf.read("OEBPS/content.opf"))
        ns = {"opf": "http://www.idpf.org/2007/opf"}
        hrefs = [it.get("href") for it in opf.find("opf:manifest", ns)]
        for href in hrefs:
            assert "OEBPS/" + href in names, href
        nav_items = [it for it in opf.find("opf:manifest", ns) if it.get("properties") == "nav"]
        assert len(nav_items) == 1
        nav = zf.read("OEBPS/nav.xhtml").decode("utf-8")
        assert 'epub:type="toc"' in nav


def test_verify_structure_flags_a_broken_file(tmp_path):
    bad = tmp_path / "bad.epub"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("META-INF/container.xml", "<container/>")
        zf.writestr("mimetype", "application/epub+zip")
    problems = verify_structure(bad)
    assert any("first entry" in p for p in problems)
