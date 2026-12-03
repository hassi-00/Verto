"""End-to-end: a typeset PDF goes in, the original paragraphs come out."""

from __future__ import annotations

from pathlib import Path

import pytest

from verto import ConversionOptions, convert
from pdfgen import PARAGRAPHS, default_spec, plain

from conftest import read_epub


def _convert(pdf: Path, out_dir: Path, **kw) -> dict:
    opts = ConversionOptions(cover="none", **kw)
    result = convert(pdf, out_dir / (pdf.stem + ".epub"), opts)
    return read_epub(result.output)


def test_paragraphs_survive_the_round_trip(book, tmp_path):
    epub = _convert(book.path, tmp_path)
    assert len(epub["chapters"]) == len(book.expected)
    for ch, (heading, paras) in zip(epub["chapters"], book.expected):
        assert ch.headings == [heading]
        assert ch.paras == paras


def test_running_headers_and_page_numbers_are_removed(book, tmp_path):
    epub = _convert(book.path, tmp_path)
    text = " ".join(" ".join(ch.paras) for ch in epub["chapters"])
    assert "LA CIUDAD DE NIEBLA" not in text
    for ch in epub["chapters"]:
        for p in ch.paras:
            assert not p.strip().isdigit(), f"page number leaked: {p!r}"


def test_hyphenation_is_undone(book, tmp_path):
    assert book.hyphen_breaks, "the fixture should have produced at least one hyphenated break"
    epub = _convert(book.path, tmp_path)
    text = " ".join(" ".join(ch.paras) for ch in epub["chapters"])
    for head, tail in book.hyphen_breaks:
        joined = head[:-1] + tail
        assert joined.split()[0].strip(",.;:") in text
    # a real compound word keeps its hyphen even when broken at the line end
    assert "ciencia-ficción" in text
    assert "cienciaficción" not in text


def test_inline_italics_and_bold_are_kept(book, tmp_path):
    epub = _convert(book.path, tmp_path)
    html = "\n".join(ch.xml for ch in epub["chapters"])
    assert "<i>despacio,</i>" in html
    assert "<i>su</i>" in html
    assert "<b>todavía.</b>" in html


def test_metadata_and_language(book, tmp_path):
    epub = _convert(book.path, tmp_path)
    assert epub["meta"]["title"] == "La ciudad de niebla"
    assert epub["meta"]["author"] == "Autora Inventada"
    assert epub["meta"]["language"] == "es"
    assert epub["meta"]["identifier"].startswith("urn:uuid:")


def test_toc_lists_every_chapter(book, tmp_path):
    epub = _convert(book.path, tmp_path)
    assert epub["toc"] == [h for h, _ in book.expected]


def test_identifier_is_stable_for_the_same_pdf(book, tmp_path):
    a = _convert(book.path, tmp_path / "a")
    b = _convert(book.path, tmp_path / "b")
    assert a["meta"]["identifier"] == b["meta"]["identifier"]


def test_outline_drives_the_chapters(build, tmp_path):
    spec = default_spec(outline=True)
    spec.chapters = [("Uno", PARAGRAPHS[:2]), ("Dos", PARAGRAPHS[2:4]), ("Tres", PARAGRAPHS[4:6])]
    built = build(spec, "outline.pdf")
    epub = _convert(built.path, tmp_path)
    assert epub["toc"] == ["Uno", "Dos", "Tres"]
    assert [ch.headings for ch in epub["chapters"]] == [["Uno"], ["Dos"], ["Tres"]]
    for ch, (_, paras) in zip(epub["chapters"], built.expected):
        assert ch.paras == paras


def test_ragged_right_text_without_hyphenation(build, tmp_path):
    spec = default_spec(justified=False, hyphenate=False)
    built = build(spec, "ragged.pdf")
    epub = _convert(built.path, tmp_path)
    for ch, (heading, paras) in zip(epub["chapters"], built.expected):
        assert ch.headings == [heading]
        assert ch.paras == paras


def test_images_and_captions(build, tmp_path):
    spec = default_spec()
    spec.images = {(0, 0): (240, 160), (1, 1): (200, 200)}
    spec.captions = {(0, 0): "Figura 1. La plaza bajo la niebla."}
    built = build(spec, "images.pdf")
    epub = _convert(built.path, tmp_path)
    assert epub["chapters"][0].images == ["../images/img0001.png"] or epub["chapters"][0].images == ["../images/img0001.jpg"]
    assert any(n.startswith("OEBPS/images/img0001.") for n in epub["names"])
    assert any(n.startswith("OEBPS/images/img0002.") for n in epub["names"])
    first = epub["chapters"][0]
    assert "Figura 1. La plaza bajo la niebla." in first.paras
    idx = first.paras.index("Figura 1. La plaza bajo la niebla.")
    assert first.classes[idx] == "caption"
    body = [p for p, c in zip(first.paras, first.classes) if c != "caption"]
    assert body == built.expected[0][1]


def test_footnotes_move_to_chapter_end(build, tmp_path):
    spec = default_spec()
    spec.footnotes = {(0, 1): "La biblioteca existe todavía, aunque con otro nombre."}
    built = build(spec, "notes.pdf")
    epub = _convert(built.path, tmp_path)
    first = epub["chapters"][0]
    assert first.footnotes and "La biblioteca existe todavía" in first.footnotes[0]
    assert "<sup>1</sup>" in first.xml
    # the body paragraphs are intact apart from the marker
    stripped = [p.replace(" 1", "").replace("1", "") if p.endswith("1") else p for p in first.paras]
    assert stripped[0] == built.expected[0][1][0]
    assert not any("La biblioteca existe todavía" in p for p in first.paras)


def test_two_column_layout_reads_in_order(build, tmp_path):
    spec = default_spec(columns=2, indent=14.0)
    spec.chapters = [("Capítulo 1", PARAGRAPHS[:5])]
    built = build(spec, "columns.pdf")
    epub = _convert(built.path, tmp_path)
    assert epub["chapters"][0].paras == built.expected[0][1]


def test_title_page_becomes_the_cover(build, tmp_path):
    spec = default_spec(title_page=True)
    built = build(spec, "cover.pdf")
    result = convert(built.path, tmp_path / "cover.epub", ConversionOptions())
    epub = read_epub(result.output)
    assert "OEBPS/images/cover.jpg" in epub["names"]
    assert "OEBPS/cover.xhtml" in epub["names"]
    assert epub["spine"][0] == "cover"
    # the title page text is not repeated as a chapter
    assert len(epub["chapters"]) == len(built.expected)
    assert epub["chapters"][0].headings == ["Capítulo 1"]


def test_page_range(book, tmp_path):
    epub = _convert(book.path, tmp_path, pages=f"{book.chapter_pages[1]}-")
    assert epub["chapters"][0].headings == ["Capítulo 2"]


def test_plain_helper_strips_markup():
    assert plain("uno *dos* **tres**, cuatro") == "uno dos tres, cuatro"
