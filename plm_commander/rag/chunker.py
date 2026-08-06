"""Document chunking for the RAG pipeline.

Splits source documents into reasonably sized, overlapping chunks while
staying heading-aware for structured text (markdown runbooks/SOPs).
"""

from __future__ import annotations

import re

_HEADING_RE = re.compile(r"^#{1,3}\s+(.+)$")


def chunk_text(text: str, chunk_size: int = 512, overlap: int = 64) -> list[str]:
    """Chunk free text with a sliding window and overlap."""
    text = text.strip()
    if not text:
        return []
    chunks: list[str] = []
    step = max(1, chunk_size - overlap)
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        start += step
    return chunks


def _heading_blocks(text: str) -> list[tuple[str, str]]:
    """Split a markdown-ish document into (heading, body) blocks."""
    blocks: list[tuple[str, str]] = []
    current_heading = "Untitled Section"
    current_lines: list[str] = []
    for line in text.splitlines():
        m = _HEADING_RE.match(line.strip())
        if m and current_lines:
            blocks.append((current_heading, "\n".join(current_lines).strip()))
            current_lines = []
            current_heading = m.group(1)
        elif m:
            current_heading = m.group(1)
        else:
            current_lines.append(line)
    if current_lines:
        blocks.append((current_heading, "\n".join(current_lines).strip()))
    return blocks


def chunk_document(
    text: str,
    source: str,
    doc_type: str,
    chunk_size: int = 512,
    overlap: int = 64,
) -> list[dict]:
    """Return list of chunk payloads with metadata for ChromaDB."""
    payloads: list[dict] = []
    for heading, body in _heading_blocks(text):
        for chunk in chunk_text(body, chunk_size, overlap):
            payloads.append(
                {
                    "text": chunk,
                    "metadata": {
                        "source": source,
                        "doc_type": doc_type,
                        "section": heading,
                    },
                }
            )
    return payloads