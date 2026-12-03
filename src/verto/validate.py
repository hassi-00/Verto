"""EPUB sanity checks: a fast structural check that needs nothing but
Python, and an optional wrapper around the official EPUBCheck (Java)."""

from __future__ import annotations

import os
import posixpath
import shutil
import subprocess
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

OPF_NS = "{http://www.idpf.org/2007/opf}"
CONTAINER_NS = "{urn:oasis:names:tc:opendocument:xmlns:container}"


def verify_structure(epub_path: str | Path) -> list[str]:
    """Return a list of problems (empty when the container looks sound)."""
    problems: list[str] = []
    path = Path(epub_path)
    if not zipfile.is_zipfile(path):
        return ["not a zip file"]
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        if not names or names[0] != "mimetype":
            problems.append("'mimetype' must be the first entry")
        else:
            info = zf.getinfo("mimetype")
            if info.compress_type != zipfile.ZIP_STORED:
                problems.append("'mimetype' must be stored uncompressed")
            if zf.read("mimetype") != b"application/epub+zip":
                problems.append("'mimetype' has the wrong content")
        if "META-INF/container.xml" not in names:
            return problems + ["META-INF/container.xml is missing"]
        try:
            container = ET.fromstring(zf.read("META-INF/container.xml"))
        except ET.ParseError as exc:
            return problems + [f"container.xml is not well-formed: {exc}"]
        rootfile = container.find(f".//{CONTAINER_NS}rootfile")
        if rootfile is None or not rootfile.get("full-path"):
            return problems + ["container.xml has no rootfile"]
        opf_path = rootfile.get("full-path", "")
        if opf_path not in names:
            return problems + [f"package document {opf_path} is missing"]
        try:
            opf = ET.fromstring(zf.read(opf_path))
        except ET.ParseError as exc:
            return problems + [f"{opf_path} is not well-formed: {exc}"]
        base = posixpath.dirname(opf_path)
        metadata = opf.find(f"{OPF_NS}metadata")
        if metadata is None:
            problems.append("package has no <metadata>")
        else:
            for tag in ("identifier", "title", "language"):
                el = metadata.find(f"{{http://purl.org/dc/elements/1.1/}}{tag}")
                if el is None or not (el.text or "").strip():
                    problems.append(f"dc:{tag} is missing or empty")
            if metadata.find(f"{OPF_NS}meta[@property='dcterms:modified']") is None:
                problems.append("dcterms:modified is missing")
        manifest = opf.find(f"{OPF_NS}manifest")
        ids: dict[str, str] = {}
        has_nav = False
        if manifest is None:
            problems.append("package has no <manifest>")
        else:
            for item in manifest.findall(f"{OPF_NS}item"):
                href = item.get("href", "")
                full = posixpath.normpath(posixpath.join(base, href)) if base else href
                ids[item.get("id", "")] = full
                if full not in names:
                    problems.append(f"manifest item {href} is not in the container")
                    continue
                if "nav" in (item.get("properties") or "").split():
                    has_nav = True
                media = item.get("media-type", "")
                if media in ("application/xhtml+xml", "application/x-dtbncx+xml"):
                    try:
                        ET.fromstring(zf.read(full))
                    except ET.ParseError as exc:
                        problems.append(f"{href} is not well-formed XML: {exc}")
            if not has_nav:
                problems.append("no navigation document (properties='nav') in the manifest")
        spine = opf.find(f"{OPF_NS}spine")
        if spine is None or not spine.findall(f"{OPF_NS}itemref"):
            problems.append("spine is empty")
        else:
            for ref in spine.findall(f"{OPF_NS}itemref"):
                if ref.get("idref") not in ids:
                    problems.append(f"spine references unknown item {ref.get('idref')}")
    return problems


def find_epubcheck(explicit: str | None = None) -> str | None:
    """Locate an epubcheck.jar: explicit path, $EPUBCHECK_JAR, or tools/epubcheck*/."""
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("EPUBCHECK_JAR")
    if env:
        candidates.append(Path(env))
    here = Path(__file__).resolve().parents[2]
    candidates.extend(sorted(here.glob("tools/epubcheck*/epubcheck.jar")))
    home = Path.home() / ".verto"
    candidates.extend(sorted(home.glob("epubcheck*/epubcheck.jar")))
    for c in candidates:
        if c.is_file():
            return str(c)
    return None


def run_epubcheck(epub_path: str | Path, jar: str | None = None) -> tuple[int, str]:
    """Run EPUBCheck.  Returns (exit code, combined output).  Exit code -1
    means the jar or Java could not be found."""
    jar = find_epubcheck(jar)
    java = shutil.which("java")
    if jar is None or java is None:
        return -1, "EPUBCheck not available (need Java and epubcheck.jar; see README)."
    proc = subprocess.run(
        [java, "-jar", jar, str(epub_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, (proc.stdout + proc.stderr).strip()
