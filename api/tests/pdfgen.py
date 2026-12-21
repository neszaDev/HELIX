import zlib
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


def _assemble(objects: list[bytes]) -> bytes:
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(out)


def heavy_pdf() -> bytes:
    """One page whose tiny compressed content stream inflates to ~6 MB of text operators."""
    stream = zlib.compress(b"BT /F1 11 Tf 72 740 Td (spam spam spam) Tj ET\n" * 130_000, 9)
    return _assemble(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [4 0 R] /Count 1 >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>",
            b"<< /Length %d /Filter /FlateDecode >>\nstream\n%s\nendstream" % (len(stream), stream),
        ]
    )


def cyclic_pdf() -> bytes:
    """A page tree whose /Kids points back at itself."""
    return _assemble(
        [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [2 0 R] /Count 1 >>"]
    )


def no_pages_pdf() -> bytes:
    return _assemble([b"<< /Type /Catalog >>"])
