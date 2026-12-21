from io import BytesIO

from pypdf import PdfReader, PdfWriter

from app.cli.pdf import text_pdf


def make_pdf(pages: list[str], *, encrypt: str | None = None, text_layer: bool = True) -> bytes:
    data = text_pdf(pages, text_layer=text_layer)
    if encrypt is None:
        return data
    writer = PdfWriter(clone_from=PdfReader(BytesIO(data)))
    writer.encrypt(encrypt, algorithm="RC4-128")
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()
