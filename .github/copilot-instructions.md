# PLM Commander project instructions

## Project overview

- This is a Python proof of concept for an AI-assisted PLM support pipeline.
- Keep all enterprise integrations mock-only. Never connect to real ServiceNow,
  Jira, Teams, Email, or other production systems.
- The core package is framework-agnostic: domain models and agent logic must
  not import FastAPI or Streamlit.

## Architecture and boundaries

- Put shared domain types in `plm_commander/models.py`. Keep Pydantic models
  serializable with `model_dump(mode="json")`.
- Add or change specialised agents under `plm_commander/agents/`. Concrete
  agents implement `Agent.run()` and mutate/return the shared
  `AnalysisResult`; use a `*Runner` wrapper for timeline emission when the
  agent participates in the Commander pipeline.
- Keep the pipeline sequence in `plm_commander/agents/commander.py`.
  `plm_commander/services/orchestrator.py` is the shared entry point used by
  the CLI, API, and UI.
- Preserve the existing protocol/implementation split. Integration contracts
  belong in protocol modules such as `plm_commander/servicenow/backend.py`;
  mock implementations remain replaceable without changing agent code.
- Keep the event bus and timeline shape compatible with the API and Streamlit
  UI. Timeline events are emitted through `plm_commander/events.py`.
- Keep API schemas and route behavior in `api/`; use core models rather than
  duplicating domain structures in route handlers.
- Keep Streamlit-specific state and rendering in `ui/`; use
  `ui/common.py` helpers for shared orchestration and session behavior.

## Configuration and data

- Read runtime settings from `plm_commander/config.py`. Settings use the
  `PLM_` environment prefix and `.env`; add new settings there rather than
  reading environment variables directly in feature code.
- Treat `data/` as the mock dataset. Incident-specific data may require
  matching entries in `data/incidents/`, `data/logs/`, and
  `data/knowledge/incidents/<INCIDENT>/`.
- Preserve incident isolation: each incident's log and knowledge package
  must be distinct. Do not introduce shared knowledge or hard-coded output
  for a single demo incident.
- When changing knowledge layout or indexed content, update
  `knowledge_index_version` in `plm_commander/config.py` so persistent
  ChromaDB indexes rebuild.
- Do not commit runtime artifacts such as `.chromadb/`,
  `data/incidents/incidents_store.json`, generated integration output, or
  `.env`.

## Python conventions

- Follow existing Python style: future annotations, explicit type hints,
  Pydantic v2 APIs, and small focused classes/functions.
- Reuse existing helpers and protocols before adding a new abstraction.
- Prefer dependency injection for testability (`service_now`, `store`, and
  emit callbacks already follow this pattern).
- Surface errors explicitly. Use the existing Loguru logger for diagnostics;
  do not silently swallow exceptions.

## Testing and validation

- Use `python -m pytest -q` for the full suite.
- For a focused change, run `python -m pytest -q tests/<test_file>.py`.
- Tests use temporary directories, `FallbackEmbeddingProvider`, and isolated
  mock ServiceNow fixtures from `tests/conftest.py`. Reuse these fixtures
  instead of touching persistent runtime data.
- Add or update tests for behavior changes. Cover both resolved and escalated
  paths when modifying the Commander pipeline.
- Keep data-driven tests aligned with incident-specific logs, expected root
  causes, recommendations, and knowledge packages.
- After API route or schema changes, run `tests/test_api.py`. After agent,
  pipeline, or patch-back changes, run `tests/test_orchestrator.py` and
  `tests/test_data_driven.py`.

## Common commands

- Install dependencies: `pip install -r requirements.txt`
- Seed mock ServiceNow: `python run_cli.py --seed`
- Analyze an incident: `python run_cli.py INC0012345`
- Start the API: `uvicorn api.main:app --reload`
- Start the dashboard: `streamlit run ui/app.py`
