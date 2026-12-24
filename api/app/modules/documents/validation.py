import unicodedata
from dataclasses import dataclass
from pathlib import PurePosixPath

from app.core.config import Settings
from app.core.errors import ApiError
from app.modules.ingestion.extract import ExtractError, extract, open_pdf

PDF, TXT = "application/pdf", "text/plain"
_EXTENSIONS = {".pdf": PDF, ".txt": TXT}
UNSUPPORTED = "Only PDF and TXT files are supported."


@dataclass(frozen=True, slots=True)
class Validated:
    mime: str
    page_count: int | None
    safe_name: str


def safe_filename(name: str) -> str:
    """Display-only name: last path segment, no control characters, at most 200 chars."""
    base = PurePosixPath(name.replace("\\", "/")).name
    clean = "".join(ch for ch in base if unicodedata.category(ch)[0] != "C").strip()
    suffix = PurePosixPath(clean).suffix if len(clean) > 200 else ""
    if 1 < len(suffix) <= 10:  # cut the stem, not the extension the type check reads
        return clean[: 200 - len(suffix)] + suffix
    return clean[:200] or "document"


def validate_upload(filename: str, data: bytes, settings: Settings) -> Validated:
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise ApiError(413, "file_too_large", f"Files can be at most {settings.max_upload_mb} MB.")
    if not data.strip():
        raise ApiError(400, "empty_document", "The file is empty.")
    name = safe_filename(filename)
    sniffed = PDF if data.startswith(b"%PDF-") else TXT
    if _EXTENSIONS.get(PurePosixPath(name).suffix.lower()) != sniffed:
        raise ApiError(400, "unsupported_file", UNSUPPORTED)
    try:
        if sniffed == PDF:
            pages = len(open_pdf(data).pages)
            if pages > settings.max_pdf_pages:
                detail = f"PDFs can have at most {settings.max_pdf_pages} pages."
                raise ApiError(400, "unsupported_file", detail)
            return Validated(PDF, pages, name)
        extract(data, TXT)  # rejects binary content such as a renamed executable
    except ExtractError as exc:
        raise ApiError(400, "unsupported_file", str(exc)) from None
    return Validated(TXT, None, name)
