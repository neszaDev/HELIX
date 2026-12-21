import logging
from dataclasses import dataclass
from io import BytesIO

from pypdf import PdfReader

log = logging.getLogger("helix.ingestion")


@dataclass(frozen=True, slots=True)
class Page:
    number: int | None  # 1-based for PDF, None for TXT
    text: str


class ExtractError(Exception):
    """Carries a message that is safe to show the user."""


def open_pdf(data: bytes) -> PdfReader:
    try:
        reader = PdfReader(BytesIO(data))
        encrypted = reader.is_encrypted
    except Exception as exc:
        log.info("pdf unreadable: %s", type(exc).__name__)
        raise ExtractError("The PDF could not be read.") from None
    if encrypted:
        raise ExtractError("Password-protected PDFs are not supported.")
    return reader


def extract(data: bytes, mime: str) -> list[Page]:
    if mime == "application/pdf":
        reader = open_pdf(data)
        try:
            return [Page(i, p.extract_text() or "") for i, p in enumerate(reader.pages, start=1)]
        except Exception as exc:
            log.info("pdf text extraction failed: %s", type(exc).__name__)
            raise ExtractError("The PDF could not be read.") from None
    if b"\x00" in data:
        raise ExtractError("The text file contains binary data.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    return [Page(None, text)]
