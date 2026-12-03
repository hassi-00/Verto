"""Stage 8: title, author, language and identifier."""

from __future__ import annotations

import hashlib
import re
import uuid
from collections import Counter
from pathlib import Path

from .model import Paragraph

_JUNK_TITLE = re.compile(
    r"^(?:untitled(?: document)?|sin t[ií]tulo|documento?\d*|document\d*|new document|nuevo documento|title|t[ií]tulo|"
    r"microsoft word|pdf|book|libro|print|output|final|borrador|draft|manuscrito|manuscript)$",
    re.I,
)
_FILE_EXT = re.compile(r"\.(?:docx?|pdf|indd?|qxd|odt|tex|rtf|txt|pages|epub|md|fdx)$", re.I)
_PREFIXES = ("microsoft word - ", "microsoft powerpoint - ", "untitled - ", "print - ")
_JUNK_AUTHOR = re.compile(
    r"^(?:admin(?:istrator)?|user|usuario|windows user|owner|propietario|pc|hp|dell|lenovo|asus|acer|"
    r"unknown|desconocido|autor|author|default|invitado|guest|home|casa|.*@.*)$",
    re.I,
)


def clean_meta_title(title: str | None) -> str | None:
    if not title:
        return None
    t = " ".join(title.split())
    low = t.lower()
    for pre in _PREFIXES:
        if low.startswith(pre):
            t = t[len(pre) :]
            low = t.lower()
    t = _FILE_EXT.sub("", t).strip(" -_")
    if "_" in t and " " not in t:
        t = t.replace("_", " ")
    if not t or _JUNK_TITLE.match(t) or len(t) < 2:
        return None
    if re.fullmatch(r"[\W\d_]+", t):
        return None
    return t


def clean_meta_author(author: str | None) -> str | None:
    if not author:
        return None
    a = " ".join(author.split()).strip(" -_;,")
    if not a or _JUNK_AUTHOR.match(a) or len(a) < 2:
        return None
    return a


def title_from_filename(path: str | Path) -> str:
    stem = Path(path).stem
    stem = re.sub(r"[_\.]+", " ", stem)
    stem = re.sub(r"\s+", " ", stem).strip()
    stem = re.sub(r"^\d{1,3}[\s\-.)]+", "", stem)  # leading numbering
    return stem or "Untitled"


def guess_title(meta_title: str | None, paras: list[Paragraph], path: str | Path) -> str:
    t = clean_meta_title(meta_title)
    if t:
        return t
    pages = [p.page for p in paras if p.page >= 0]
    if pages:
        first = min(pages)
        heads = [p for p in paras if p.kind == "heading" and first <= p.page <= first + 2 and 2 <= len(p.text) <= 120]
        if heads:
            best = max(heads, key=lambda p: (p.size, -p.page))
            return " ".join(best.text.split())
    return title_from_filename(path)


def make_identifier(pdf_bytes_or_path: bytes | str | Path) -> str:
    if isinstance(pdf_bytes_or_path, (str, Path)):
        h = hashlib.sha256()
        with open(pdf_bytes_or_path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        digest = h.hexdigest()
    else:
        digest = hashlib.sha256(pdf_bytes_or_path).hexdigest()
    return "urn:uuid:" + str(uuid.uuid5(uuid.NAMESPACE_URL, "verto:" + digest))


# -------------------------------------------------------------- language

_STOPWORDS: dict[str, set[str]] = {
    "es": set(
        "de la que el en y a los del se las por un para con no una su al lo como más pero sus le ya o este sí porque "
        "esta entre cuando muy sin sobre también me hasta hay donde quien desde todo nos durante todos uno les ni contra "
        "otros ese eso ante ellos esto mí antes algunos qué unos yo otro otras otra él tanto esa estos mucho quienes nada "
        "muchos cual poco ella estar estas algunas algo nosotros había era fue ser está están son tiene tenía hacia aquí "
        "así sólo solo aunque mientras después siempre entonces cada vez".split()
    ),
    "en": set(
        "the of and to in a is that for it as was with be by on not he i this are or his from at which but have an had "
        "they you were their one all we can her has there been if more when will would who so no she them than into "
        "its about out up what some could him only other then these two may first any my now such like our over very "
        "said just also back after before where did through".split()
    ),
    "fr": set(
        "le la les de des du un une et à en que qui dans pour pas sur ne se ce il elle au aux par plus avec sont est ou "
        "son sa ses mais nous vous ils leur cette ces comme tout été être était avait fait bien même aussi encore sans "
        "très où quand ont lui moi toi".split()
    ),
    "de": set(
        "der die und in den von zu das mit sich des auf für ist im dem nicht ein eine als auch es an werden aus er hat "
        "dass sie nach wird bei einer um am sind noch wie einem über einen so zum war haben nur oder aber vor zur bis "
        "mehr durch man sein wurde sei ich wir ihr euch mich dich".split()
    ),
    "it": set(
        "di che e il la a un in per è non una sono le si da con come lo ma anche del al più ha gli della nel alla "
        "questo quella sua suo era hanno essere aveva molto tutto anche così quando dove sempre dopo prima perché ogni "
        "loro noi voi".split()
    ),
    "pt": set(
        "de a o que e do da em um para é com não uma os no se na por mais as dos como mas foi ao ele das tem à seu sua "
        "ou ser quando muito há nos já está eu também só pelo pela até isso ela entre era depois sem mesmo aos ter "
        "seus quem nas me esse eles estão você tinha foram essa num nem suas meu às minha têm numa pelos elas".split()
    ),
    "ca": set(
        "de la el i a que en les els per amb un una del al és no es més com ho seva seu però això aquest aquesta tot "
        "molt també hi ha sense fins quan on ja són era havia van ser està fer només així doncs".split()
    ),
}

_WORD_RE = re.compile(r"[^\W\d_]+")


def detect_language(text: str, min_words: int = 40) -> str:
    """Guess the language from stopword frequencies.  Returns a BCP 47 tag
    (``es``, ``en``...) or ``und`` when there is not enough evidence."""
    words = [w.lower() for w in _WORD_RE.findall(text)]
    if len(words) < min_words:
        return "und"
    counts = Counter(words)
    scores: dict[str, float] = {}
    for lang, stop in _STOPWORDS.items():
        scores[lang] = sum(counts[w] for w in stop)
    best = max(scores, key=scores.get)  # type: ignore[arg-type]
    total = len(words)
    if scores[best] / total < 0.08:
        return "und"
    ranked = sorted(scores.values(), reverse=True)
    if len(ranked) > 1 and ranked[1] > 0 and ranked[0] / ranked[1] < 1.15:
        # too close to call between two languages: still return the best,
        # readers only use it for hyphenation and dictionaries
        return best
    return best
