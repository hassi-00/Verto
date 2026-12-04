"""verto: convert PDF books into clean, structured EPUB 3 files."""

__version__ = "1.0.2"

from .convert import ConversionError, ConversionOptions, ConversionResult, convert  # noqa: E402

__all__ = ["ConversionError", "ConversionOptions", "ConversionResult", "convert", "__version__"]
