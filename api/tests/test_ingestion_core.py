import itertools
import math

import pytest

from app.infrastructure.embeddings import count_tokens, embed_passages, embed_query
from app.modules.ingestion.chunk import chunk
from app.modules.ingestion.extract import ExtractError, Page, extract
from app.modules.ingestion.normalize import normalize
from tests.pdfgen import heavy_pdf, make_pdf

SENT = "Opened boxes of floor tiles can be returned within thirty days with a receipt."


def test_extract_pdf_pages_numbered_from_1() -> None:
    pages = extract(make_pdf(["First page text.", "Second page text."]), "application/pdf")
    assert [p.number for p in pages] == [1, 2]
    assert "Second page text." in pages[1].text


def test_extract_rejects_encrypted_and_garbage() -> None:
    with pytest.raises(ExtractError, match="Password-protected"):
        extract(make_pdf(["secret"], encrypt="pw"), "application/pdf")
    with pytest.raises(ExtractError):
        extract(b"%PDF-1.4 not really a pdf", "application/pdf")


def test_extract_txt_cp1252_and_bom() -> None:
    assert extract("\ufeffCafé grout".encode(), "text/plain") == [Page(None, "Café grout")]
    assert extract("Café “grout”".encode("cp1252"), "text/plain")[0].text == "Café “grout”"
    with pytest.raises(ExtractError):
        extract(b"text\x00with nul", "text/plain")


def test_extract_txt_keeps_utf8_when_one_byte_is_bad() -> None:
    # brief §9 M2: one stray byte used to switch the whole file to cp1252 ("CafÃ©")
    text = extract("Café grout — ".encode() + b"\xff" + " Größe".encode(), "text/plain")[0].text
    assert text == "Café grout — \ufffd Größe"
    assert extract("a \ufffd b".encode(), "text/plain")[0].text == "a \ufffd b"


def test_normalize_dehyphenates_and_strips_repeated_headers() -> None:
    pages = [
        Page(
            n,
            f"Bricklore Returns Policy\nBody {n} an exam-\nple here, case {n}.\n\nPage {n} of 4",
        )
        for n in range(1, 5)
    ]
    out = normalize(pages)
    assert [p.number for p in out] == [1, 2, 3, 4]
    for p in out:
        assert "Bricklore Returns Policy" not in p.text
        assert "Page" not in p.text
        assert "example here, case" in p.text


def test_normalize_keeps_header_on_short_documents() -> None:
    pages = [Page(1, "Delivery Policy\nWe deliver."), Page(2, "Delivery Policy\nOn weekdays.")]
    assert normalize(pages)[0].text.startswith("Delivery Policy")


def test_chunk_respects_size_and_overlap() -> None:
    text = " ".join(f"{SENT[:-1]} number {i}." for i in range(60))
    chunks = chunk([Page(1, text)], size=80, overlap=20)
    assert len(chunks) > 3
    assert all(c.token_count <= 80 for c in chunks)
    assert [c.index for c in chunks] == list(range(len(chunks)))
    for a, b in itertools.pairwise(chunks):
        last_sentence = a.text.rsplit(". ", 1)[-1]
        assert last_sentence in b.text


def test_chunk_keeps_page_numbers() -> None:
    chunks = chunk([Page(1, SENT), Page(2, SENT), Page(3, SENT)], size=700, overlap=100)
    assert [c.page for c in chunks] == [1, 2, 3]


def test_chunk_never_empty() -> None:
    chunks = chunk([Page(1, "   \n\n  "), Page(2, SENT), Page(3, "")], size=700, overlap=100)
    assert [c.page for c in chunks] == [2]
    assert all(c.text.strip() for c in chunks)


def test_chunk_splits_overlong_sentence() -> None:
    table = " | ".join(f"SKU-{i} 20kg cement bag" for i in range(200))
    chunks = chunk([Page(None, table)], size=64, overlap=8)
    assert len(chunks) > 5
    assert all(0 < c.token_count <= 64 for c in chunks)
    assert all(c.page is None for c in chunks)


def test_embed_dims_and_normalised() -> None:
    vectors = embed_passages([SENT, "Delivery is free above 500 euros."])
    assert len(vectors) == 2
    for v in vectors:
        assert len(v) == 384
        assert math.isclose(math.sqrt(sum(x * x for x in v)), 1.0, abs_tol=1e-3)
    assert count_tokens("hello world") == 2


def test_query_and_passage_embeddings_rank_relevant_text_first() -> None:
    docs = [SENT, "Our trade counter opens at 7am on weekdays.", "Cement must be stored dry."]
    vectors = embed_passages(docs)
    q = embed_query("Can a customer return opened tiles?")
    scores = [sum(a * b for a, b in zip(q, v, strict=True)) for v in vectors]
    assert scores.index(max(scores)) == 0


def test_normalize_keeps_numbers_steps_and_codes() -> None:
    txt = normalize(
        [Page(None, "Zone\nCharge (EUR)\nA\n15\nB\n25\n\nchanged in\n2024\nafter review")]
    )
    assert "15" in txt[0].text and "25" in txt[0].text and "2024" in txt[0].text
    pages = [
        # Body lines differ per page: an identical last line on every page reads as a footer.
        Page(n, f"Step {n}\nMix the grout.\nSee the table below.\nCode BRK-\n2040 ships day {n}.")
        for n in (1, 2, 3)
    ]
    out = normalize(pages)
    for n, p in zip((1, 2, 3), out, strict=True):
        assert f"Step {n}" in p.text and "See the table below." in p.text
        assert "BRK-2040" in p.text


def test_normalize_strips_varying_page_footers() -> None:
    pages = [Page(n, f"Body text {n}.\nReturns Policy - Page {n}") for n in (1, 2, 3)]
    assert [p.text for p in normalize(pages)] == ["Body text 1.", "Body text 2.", "Body text 3."]


def test_chunk_hard_split_never_exceeds_size() -> None:
    chunks = chunk([Page(None, "supercalifragilistic " * 40)], size=11, overlap=2)
    assert chunks and all(c.token_count <= 11 for c in chunks)


def test_chunk_caps_unbroken_runs() -> None:
    chunks = chunk([Page(None, "A" * 5000 + " end.")], size=64, overlap=8)
    assert all(len(c.text) <= 200 for c in chunks)


def test_extract_rejects_overly_complex_pdf_page() -> None:
    with pytest.raises(ExtractError, match="too complex"):
        extract(heavy_pdf(), "application/pdf")


def test_extract_caps_total_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.modules.ingestion.extract.MAX_TEXT_CHARS", 50)
    with pytest.raises(ExtractError, match="too long"):
        extract(make_pdf(["x" * 40, "y" * 40]), "application/pdf")
    with pytest.raises(ExtractError, match="too long"):
        extract(b"z" * 60, "text/plain")
