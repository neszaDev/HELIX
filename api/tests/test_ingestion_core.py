import itertools
import math

import pytest

from app.infrastructure.embeddings import count_tokens, embed_passages, embed_query
from app.modules.ingestion.chunk import chunk
from app.modules.ingestion.extract import ExtractError, Page, extract
from app.modules.ingestion.normalize import normalize
from tests.pdfgen import make_pdf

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


def test_normalize_dehyphenates_and_strips_repeated_headers() -> None:
    pages = [
        Page(n, f"Bricklore Returns Policy\nBody {n} mentions an exam-\nple here.\n\nPage {n} of 4")
        for n in range(1, 5)
    ]
    out = normalize(pages)
    assert [p.number for p in out] == [1, 2, 3, 4]
    for p in out:
        assert "Bricklore Returns Policy" not in p.text
        assert "Page" not in p.text
        assert "example here." in p.text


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
