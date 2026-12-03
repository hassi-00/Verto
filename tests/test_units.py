from __future__ import annotations

from collections import Counter

import pytest

from verto.analyze import is_page_number
from verto.convert import ConversionError, parse_pages
from verto.extract import clean_text
from verto.metadata import clean_meta_author, clean_meta_title, detect_language, title_from_filename
from verto.paragraphs import decide_hyphen


@pytest.mark.parametrize(
    "text,expected",
    [
        ("12", True),
        ("- 12 -", True),
        ("Página 34", True),
        ("Page 3 of 10", True),
        ("xiv", True),
        ("12 de 300", True),
        ("Capítulo 12", False),
        ("1984 fue un año extraño", False),
        ("", False),
    ],
)
def test_page_numbers(text, expected):
    assert is_page_number(text) is expected


def test_clean_text_expands_ligatures_and_drops_junk():
    assert clean_text("\ufb01n\ufb02\u00a0x\u0000y") == "finfl xy"
    assert clean_text("\ue000caf\u00e9") == "café"
    assert clean_text("cafe\u0301") == "café"


def test_dehyphenation_uses_the_books_own_vocabulary():
    vocab = Counter({"paciente": 3, "ciencia-ficción": 2, "ficción": 1})
    assert decide_hyphen("muy pa-", "ciente y", vocab) == "join"
    assert decide_hyphen("de ciencia-", "ficción dura", vocab) == "keep"
    assert decide_hyphen("algo des-", "conocido", vocab) == "join"  # no evidence: join
    assert decide_hyphen("Jean-", "Paul Sartre", vocab) == "keep"  # capitalised: a real hyphen
    assert decide_hyphen("pala\u00ad", "bra", vocab) == "join"  # soft hyphen


def test_title_cleanup():
    assert clean_meta_title("Microsoft Word - novela_final.docx") == "novela final"
    assert clean_meta_title("untitled") is None
    assert clean_meta_title("  ") is None
    assert clean_meta_title("El Quijote") == "El Quijote"
    assert title_from_filename("C:/libros/03 - la_ciudad.pdf") == "la ciudad"


def test_author_cleanup():
    assert clean_meta_author("Administrator") is None
    assert clean_meta_author("user@example.com") is None
    assert clean_meta_author("Autora Inventada") == "Autora Inventada"


def test_language_detection():
    es = "la niebla de la ciudad no se marchó y los vecinos que vivían en las calles del centro no lo entendían " * 3
    en = "the fog of the city did not leave and the people who lived in the streets of the centre did not understand it " * 3
    assert detect_language(es) == "es"
    assert detect_language(en) == "en"
    assert detect_language("hola") == "und"


def test_parse_pages():
    assert parse_pages("1-3,7,9-", 10) == [0, 1, 2, 6, 8, 9]
    assert parse_pages("-2", 10) == [0, 1]
    with pytest.raises(ConversionError):
        parse_pages("40-50", 10)
    with pytest.raises(ConversionError):
        parse_pages("abc", 10)
