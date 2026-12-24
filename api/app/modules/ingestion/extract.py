import logging
from dataclasses import dataclass
from io import BytesIO

from pypdf import PdfReader

log = logging.getLogger("helix.ingestion")
# Bounds keep one hostile or huge file from holding a worker for minutes (a 50 KB PDF can
# inflate to gigabytes of text through one shared content stream).
MAX_TEXT_CHARS = 2_000_000
MAX_PAGE_CONTENT_BYTES = 2_000_000
TOO_LONG = "This document is too long to index. Split it into smaller files."
TOO_COMPLEX = "This PDF is too complex to index."
UNREADABLE = "The PDF could not be read."


@dataclass(frozen=True, slots=True)
class Page:
    number: int | None  # 1-based for PDF, None for TXT
    text: str


class ExtractError(Exception):
    """Carries a message that is safe to show the user."""


def open_pdf(data: bytes) -> PdfReader:
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            raise ExtractError("Password-protected PDFs are not supported.")
        len(reader.pages)  # walks the page tree now, so a broken tree fails here
    except ExtractError:
        raise
    except Exception as exc:
        log.info("pdf unreadable: %s", type(exc).__name__)
        raise ExtractError(UNREADABLE) from None
    return reader


def _pdf_pages(reader: PdfReader) -> list[Page]:
    pages, total = [], 0
    for number, page in enumerate(reader.pages, start=1):
        contents = page.get_contents()
        if contents is not None and len(contents.get_data()) > MAX_PAGE_CONTENT_BYTES:
            raise ExtractError(TOO_COMPLEX)
        text = page.extract_text() or ""
        total += len(text)
        if total > MAX_TEXT_CHARS:
            raise ExtractError(TOO_LONG)
        pages.append(Page(number, text))
    return pages


def extract(data: bytes, mime: str) -> list[Page]:
    if mime == "application/pdf":
        reader = open_pdf(data)
        try:
            return _pdf_pages(reader)
        except ExtractError:
            raise
        except Exception as exc:
            log.info("pdf text extraction failed: %s", type(exc).__name__)
            raise ExtractError(UNREADABLE) from None
    if b"\x00" in data:
        raise ExtractError("The text file contains binary data.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        # cp1252 files almost never hold a valid UTF-8 multibyte sequence; a stray bad byte in
        # a UTF-8 file must not turn every accent into mojibake (brief §9 M2)
        text = data.decode("utf-8-sig", errors="replace")
        if not any(ord(c) > 127 and c != "\ufffd" for c in text):
            text = data.decode("cp1252", errors="replace")
    if len(text) > MAX_TEXT_CHARS:
        raise ExtractError(TOO_LONG)
    return [Page(None, text)]
