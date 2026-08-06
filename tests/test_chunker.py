"""Unit tests for the doc chunker."""

from plm_commander.rag.chunker import chunk_document, chunk_text


def test_chunk_text_splits_and_overlaps():
    text = "word " * 1000
    chunks = chunk_text(text, chunk_size=200, overlap=20)
    assert len(chunks) > 1
    assert all(len(c.split()) <= 200 for c in chunks)


def test_chunk_text_empty():
    assert chunk_text("   ") == []


def test_chunk_document_heading_blocks():
    doc = "# Section One\n\nsome body text here for the section.\n\n## Sub Two\n\nmore content.\n"
    chunks = chunk_document(doc, source="runbooks.md", doc_type="runbook", chunk_size=1000)
    assert chunks, "expected at least one chunk"
    sources = {c["metadata"]["source"] for c in chunks}
    assert sources == {"runbooks.md"}
    assert any(c["metadata"]["doc_type"] == "runbook" for c in chunks)


def test_chunk_document_preserves_section_metadata():
    doc = "# Timeout Fix\nrestart connector.\n\n# Cache\nclear cache.\n"
    chunks = chunk_document(doc, source="sop.md", doc_type="sop", chunk_size=50)
    sections = {c["metadata"]["section"] for c in chunks}
    assert "Timeout Fix" in sections
    assert "Cache" in sections