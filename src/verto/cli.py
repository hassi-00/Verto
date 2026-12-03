"""Command-line interface."""

from __future__ import annotations

import argparse
import glob
import logging
import sys
from pathlib import Path

from . import __version__
from .convert import ConversionError, ConversionOptions, analyze_pdf, convert, inspect_report
from .validate import run_epubcheck


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="verto",
        description="Convert PDF books into clean EPUB 3 files: real paragraphs, chapters, images and metadata.",
        epilog="Run without arguments (or with --gui) to open the graphical interface.",
    )
    p.add_argument("inputs", nargs="*", metavar="PDF", help="PDF file(s) to convert; wildcards are accepted")
    p.add_argument("-o", "--output", metavar="PATH", help="output .epub file, or a directory when converting several PDFs")
    meta = p.add_argument_group("metadata")
    meta.add_argument("--title", help="book title (default: PDF metadata, then the biggest heading, then the file name)")
    meta.add_argument("--author", help="author (default: PDF metadata)")
    meta.add_argument("--lang", help="language tag such as es or en (default: detected from the text)")
    look = p.add_argument_group("content")
    look.add_argument(
        "--cover",
        default="auto",
        metavar="MODE",
        help="auto (default): first page when it looks like a cover; first-page: always; none; or a path to an image",
    )
    look.add_argument("--pages", metavar="RANGE", help="pages to convert, 1-based, e.g. 5-120,130-")
    look.add_argument("--no-images", action="store_true", help="skip images")
    look.add_argument("--image-max-px", type=int, default=1600, metavar="N", help="downscale images larger than N px (default 1600)")
    look.add_argument(
        "--toc",
        choices=["auto", "outline", "headings", "none"],
        default="auto",
        help="chapter source: auto (PDF outline if present, else headings), outline, headings, none",
    )
    look.add_argument("--split-level", type=int, default=2, metavar="N", help="start a new file at headings of level <= N (default 2)")
    look.add_argument("--keep-running", action="store_true", help="keep running headers, footers and page numbers")
    look.add_argument("--no-footnotes", action="store_true", help="do not move footnotes to the end of the chapter")
    look.add_argument("--password", help="password for encrypted PDFs")
    tools = p.add_argument_group("tools")
    tools.add_argument("--inspect", action="store_true", help="print what was detected (fonts, headers, chapters) and do not convert")
    tools.add_argument("--check", action="store_true", help="validate the result with EPUBCheck (needs Java and epubcheck.jar)")
    tools.add_argument("--epubcheck", metavar="JAR", help="path to epubcheck.jar")
    tools.add_argument("--gui", action="store_true", help="open the graphical interface")
    p.add_argument("-v", "--verbose", action="count", default=0, help="-v for progress, -vv for debug output")
    p.add_argument("--version", action="version", version=f"verto {__version__}")
    return p


def options_from_args(args: argparse.Namespace) -> ConversionOptions:
    return ConversionOptions(
        title=args.title,
        author=args.author,
        language=args.lang,
        cover=args.cover,
        pages=args.pages,
        images=not args.no_images,
        image_max_px=args.image_max_px,
        toc=args.toc,
        split_level=args.split_level,
        keep_running=args.keep_running,
        footnotes=not args.no_footnotes,
        password=args.password,
    )


def _expand(inputs: list[str]) -> list[Path]:
    out: list[Path] = []
    for item in inputs:
        if any(ch in item for ch in "*?["):
            matches = sorted(glob.glob(item))
            out.extend(Path(m) for m in matches)
        else:
            out.append(Path(item))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    level = logging.WARNING if args.verbose == 0 else logging.INFO if args.verbose == 1 else logging.DEBUG
    logging.basicConfig(level=level, format="%(levelname)s %(name)s: %(message)s" if level == logging.DEBUG else "%(message)s")

    if args.gui or not args.inputs:
        if not args.inputs and not args.gui and not sys.stdin.isatty():
            parser.print_help()
            return 2
        try:
            from .gui import run_gui
        except Exception as exc:  # tkinter missing
            print(f"The graphical interface is not available ({exc}). Pass a PDF file instead.", file=sys.stderr)
            parser.print_usage()
            return 2
        run_gui(list(args.inputs) or None)
        return 0

    inputs = _expand(args.inputs)
    if not inputs:
        print("No input files matched.", file=sys.stderr)
        return 2
    options = options_from_args(args)
    if len(inputs) > 1 and args.output and not Path(args.output).is_dir():
        if Path(args.output).suffix.lower() == ".epub":
            print("With several PDFs, --output must be a directory.", file=sys.stderr)
            return 2
        Path(args.output).mkdir(parents=True, exist_ok=True)

    failures = 0
    for pdf in inputs:
        try:
            if args.inspect:
                an = analyze_pdf(pdf, options)
                try:
                    print(inspect_report(an, options))
                finally:
                    an.doc.close()
                continue
            result = convert(pdf, args.output, options)
            who = f" — {result.author}" if result.author else ""
            print(
                f"{result.output}  ({result.chapters} chapters, {result.images} images, "
                f"{result.pages} pages, {result.language}, {result.seconds:.1f}s)  «{result.title}»{who}"
            )
            for w in result.warnings:
                print(f"  note: {w}")
            if args.check:
                code, output = run_epubcheck(result.output, args.epubcheck)
                if code == -1:
                    print(f"  {output}")
                else:
                    print(output)
                    if code != 0:
                        failures += 1
        except ConversionError as exc:
            failures += 1
            print(f"error: {exc}", file=sys.stderr)
        except KeyboardInterrupt:
            print("interrupted", file=sys.stderr)
            return 130
    return 1 if failures else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
