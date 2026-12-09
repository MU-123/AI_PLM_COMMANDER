"""Loads the per-incident knowledge base into chunks for the vector store.

Each incident owns a knowledge package under:
    knowledge/incidents/<NUMBER>/
        runbook.md              -> doc_type = runbook
        sop.md                  -> doc_type = sop
        teams.md                -> doc_type = teams_history
        engineer_notes.md       -> doc_type = engineer_notes
        historical_tickets.json -> doc_type = historical_ticket

Every chunk carries metadata (incident, doc_type, source, section, doc_title)
so retrieval can be scoped to one incident (where={'incident': <NUMBER>}) and
the UI can attribute each hit to its real source. Nothing here is generated or
synthesised beyond chunking the actual files.
"""

from __future__ import annotations

import json
from pathlib import Path

from loguru import logger

from plm_commander.config import settings
from plm_commander.rag.chunker import chunk_document, chunk_text
from plm_commander.rag.vector_store import VectorStore
from plm_commander.signatures import infer_error_signature

# filename -> doc_type (must stay in sync with the KnowledgeSourceType enum)
_FILE_DOC_TYPES = {
    "runbook.md": "runbook",
    "sop.md": "sop",
    "teams.md": "teams_history",
    "engineer_notes.md": "engineer_notes",
}


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _first_heading(path: Path) -> str:
    for line in _read_text(path).splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            return stripped.lstrip("#").strip()
    return path.stem


def _doc_title(path: Path) -> str:
    return _first_heading(path) if path.suffix == ".md" else path.stem


def _package_dirs(knowledge_dir: Path) -> list[Path]:
    packages = knowledge_dir / "incidents"
    if not packages.exists():
        return []
    return [p for p in sorted(packages.iterdir()) if p.is_dir()]


def _incident_metadata(incident_dir: Path, incident_no: str) -> dict:
    path = incident_dir / f"{incident_no}.json"
    if not path.exists():
        return {}
    try:
        incident = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Bad incident dataset {}: {}", path.name, exc)
        return {}
    signature = infer_error_signature(
        " ".join(
            str(incident.get(key, ""))
            for key in ("title", "short_description", "description", "expected_root_cause")
        )
    )
    return {
        "category": str(incident.get("category", "")),
        "plm_module": str(incident.get("subcategory", "")),
        "priority": str(incident.get("priority", "")),
        "error_signature": signature,
    }


def build_chunks(
    knowledge_dir: Path | None = None,
    incident_dir: Path | None = None,
) -> list[dict]:
    kd = knowledge_dir or settings.knowledge_dir
    incident_data_dir = incident_dir or settings.incident_dir
    chunks: list[dict] = []

    for pkg in _package_dirs(kd):
        incident_no = pkg.name
        incident_metadata = _incident_metadata(incident_data_dir, incident_no)
        for path in sorted(pkg.iterdir()):
            if path.name == "historical_tickets.json":
                chunks.extend(
                    _load_ticket_chunks(path, incident_no, incident_metadata)
                )
                continue
            doc_type = _FILE_DOC_TYPES.get(path.name)
            if not doc_type:
                continue
            title = _doc_title(path)
            for chunk in chunk_document(
                _read_text(path),
                source=path.name,
                doc_type=doc_type,
                chunk_size=settings.chunk_size,
                overlap=settings.chunk_overlap,
            ):
                chunk["metadata"]["incident"] = incident_no
                chunk["metadata"]["doc_title"] = title
                chunk["metadata"].update(incident_metadata)
                chunks.append(chunk)

    logger.debug("Built {} chunks from {} incident package(s)", len(chunks), len(_package_dirs(kd)))
    return chunks


def _load_ticket_chunks(
    path: Path,
    incident_no: str,
    incident_metadata: dict | None = None,
) -> list[dict]:
    payloads: list[dict] = []
    try:
        tickets = json.loads(_read_text(path))
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Bad tickets file {}: {}", path.name, exc)
        return payloads
    for t in tickets:
        text = (
            f"Historical incident {t.get('number', '')}: {t.get('title', '')}. "
            f"{t.get('description', '')} Root cause: {t.get('root_cause', '')}. "
            f"Resolution: {t.get('resolved_solution', '')}"
        )
        for chunk in chunk_text(text, settings.chunk_size, settings.chunk_overlap):
            metadata = {
                "source": t.get("number", ""),
                "doc_type": "historical_ticket",
                "section": t.get("title", ""),
                "resolved_solution": t.get("resolved_solution", ""),
                "incident": incident_no,
                "doc_title": t.get("title", ""),
            }
            metadata.update(incident_metadata or {})
            payloads.append(
                {
                    "text": chunk,
                    "metadata": metadata,
                }
            )
    return payloads


def build_index(
    store: VectorStore | None = None,
    knowledge_dir: Path | None = None,
    incident_dir: Path | None = None,
) -> tuple[VectorStore, int]:
    store = store or VectorStore()
    chunks = build_chunks(knowledge_dir, incident_dir)
    count = store.build_index(chunks)
    return store, count
