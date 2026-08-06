# PLM Commander

An AI copilot for the PLM Support Team. PLM Commander is a **production-quality
proof of concept** that orchestrates a multi-agent AI pipeline to help L1/L2
support engineers resolve incidents faster: it analyzes ServiceNow incidents,
retrieves enterprise knowledge via a real RAG pipeline (ChromaDB), identifies
root causes, recommends ranked fixes, simulates remediation, and posts the
analysis + RCA back to ServiceNow.

> **Mock-only.** No real enterprise system is touched. ServiceNow, Jira,
> Teams and Email are all simulated, and automation is simulated only. Every
> integration sits behind a pluggable interface so real backends can be
> swapped in later without changing agent code.

## Demo Scenario

```
Incident: INC0012345
Title:    CATIA Check-in Failed
Priority: P1
Error:    "Connection timeout while accessing ENOVIA."
```

## Architecture

```
Mock ServiceNow (JSON-backed CRUD)
      │  receives INC0012345
      ▼
Commander Agent ──▶ sequences the pipeline, streams a live timeline
      │
      ├─ Incident Analysis  → classification (module / severity)
      ├─ Log Analysis       → parses data/logs/application.log, counts errors
      ├─ Knowledge RAG      → chunk → embeddings → ChromaDB → retrieval
      ├─ Root Cause Analysis→ probable cause + confidence score + evidence
      ├─ Resolution         → ranked recommendations w/ confidence
      ├─ Automation (mock)  → simulated remediation OR command preflight
      ├─ Report Generation  → markdown RCA
      └─ Update Mock ServiceNow (AI analysis, work notes, recommendations, RCA)
```

### Agent pipeline detail (`plm_commander/agents/`)
Each agent is a SOLID component implementing `Agent` (ABC) with a thin
`*Runner` wrapper that emits timeline events:

| Agent | File | Output |
|------|------|--------|
| Commander | `agents/commander.py` | orchestrates + patches ServiceNow |
| Incident Analysis | `agents/incident_analysis.py` | apps, module, severity |
| Log Analysis | `agents/log_analysis.py` | error signatures + counts |
| Knowledge RAG | `agents/knowledge_rag.py` | ranked knowledge hits |
| Root Cause | `agents/root_cause.py` | cause + confidence + evidence |
| Resolution | `agents/resolution.py` | ranked fixes |
| Automation | `agents/automation.py` | simulated actions / commands |
| Report | `agents/report.py` | markdown RCA |

### RAG pipeline (`plm_commander/rag/`)
Real chunking → embeddings → ChromaDB → retrieval:

- `chunker.py` – heading-aware chunking with overlap
- `embedder.py` – `EmbeddingProvider` protocol:
  - `RealEmbeddingProvider` → ONNX MiniLM (`all-MiniLM-L6-v2`, downloaded once)
  - `FallbackEmbeddingProvider` → deterministic hashing (offline-safe)
- `vector_store.py` – persistent ChromaDB wrapper (embeddings passed explicitly)
- `loader.py` – ingests runbooks, SOPs, historical tickets, Teams history

Embedding backend is chosen via `PLM_EMBEDDING_BACKEND=real|fallback`.

### Mock integrations
- `servicenow/mock_service_now.py` – full CRUD + work notes + AI analysis field
- `integrations/mocks.py` – MockJira, MockTeams, MockEmail (logged to JSON)
- All behind protocols/interfaces (`servicenow/backend.py`, `EmbeddingProvider`)

## Quick Start

```bash
pip install -r requirements.txt

# seed mock ServiceNow (INC0012345 + analytics seed incidents)
python run_cli.py --seed

# run the full pipeline for the demo incident
python run_cli.py INC0012345

# API
uvicorn api.main:app --reload        # http://localhost:8000/docs

# Dashboard
streamlit run ui/app.py              # http://localhost:8501
```

## Web Dashboard (Streamlit)

Enterprise dark-themed, 10 panels:

1. **Dashboards / Home** – KPIs + incident list + run analysis
2. **Incident Details** – INC0012345 fields, analysis, work notes
3. **Live Execution Timeline** – animated agent execution replay
4. **Log Viewer** – parsed evidence + raw highlighted logs
5. **Knowledge Retrieval** – RAG hits with similarity + past resolutions
6. **Root Cause Analysis** – cause + confidence + evidence
7. **Recommendations** – ranked fixes with confidence bars
8. **Automation Status** – simulated steps / commands
9. **RCA Report** – rendered + downloadable markdown
10. **Analytics** – Plotly charts (MTTR, volume, priority, confidence)

## API

| Endpoint | Description |
|----------|-------------|
| `GET /api/health` | app health + RAG stats |
| `GET /api/incidents` | list incidents |
| `GET /api/incidents/{number}` | get incident |
| `POST /api/incidents/{number}/analyze` | run the pipeline |
| `GET /api/incidents/{number}/timeline` | live execution timeline |
| `GET /api/incidents/{number}/rca` | RCA markdown + analysis |
| `GET /api/incidents/{number}/rca/download` | download RCA (.md) |
| `GET /api/dashboard` | analytics summary |

## Tests

```bash
python -m pytest -q
```

Covers the chunker, RAG (both embedders, persistence), log parsing, every
agent, the orchestrator end-to-end (asserts ServiceNow patch-back), ServiceNow
CRUD and all API endpoints.

## Configuration

Copy `.env.example` to `.env` and adjust. Key flags:

| Variable | Default | Meaning |
|----------|---------|---------|
| `PLM_EMBEDDING_BACKEND` | `real` | `real` (ONNX MiniLM) or `fallback` |
| `PLM_AUTOMATION_ENABLED` | `true` | simulate remediation vs. emit commands |
| `PLM_AUTO_PATCH_SERVICENOW` | `true` | write AI analysis back to ServiceNow |

## Project Layout

```
api/                    FastAPI app + routes + schemas
plm_commander/          core package (agents, rag, servicenow, services, integrations)
ui/                     Streamlit dashboard + dark theme + views
data/                   incidents, logs, knowledge base, integration outputs
tests/                  pytest suite
run_cli.py              CLI entry point
```

## Roadmap to Production

- Replace `MockServiceNow` with a real ServiceNow Table API client
  (implement `ServiceNowBackend`).
- Swap `FallbackEmbeddingProvider`/ONNX embedder for a hosted embedding model.
- Replace `MockJira/Teams/Email` with real clients.
- Run the pipeline as an asynchronous job with event streaming (WebSockets).
