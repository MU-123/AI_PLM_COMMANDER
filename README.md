# SupportPilot

SupportPilot is an offline-capable, agentic AI incident-resolution proof of
concept for PLM support teams. It combines deterministic Agentic RAG, local
Model Context Protocol (MCP) servers, bounded agent orchestration, human
approval, mock remediation, verification and synchronized mock ServiceNow
updates.

> **Mock-only.** No real enterprise system is contacted. ServiceNow, Jira,
> Teams and Email are simulated. Remediation is mock-only and never executes
> arbitrary shell commands.

## Demo scenario

```text
Incident: INC0012345
Title:    CATIA Check-in Failed
Priority: P1
Error:    "Connection timeout while accessing ENOVIA."
```

## Architecture

```text
CLI / FastAPI / Streamlit
          |
          v
Orchestrator
          |
          v
Commander Agent State Machine
          |
          +-- Incident Analysis
          +-- Log Analysis
          +-- Agentic RAG
          +-- Root Cause Analysis
          +-- Resolution Recommendations
          +-- Human Approval Gate
          +-- Mock Remediation
          +-- Verification
          +-- Escalation / RCA
          |
          v
MCP Manager
          |
          +-- ServiceNow MCP
          +-- Knowledge MCP
          +-- PLM Operations MCP
          |
          v
JSON-backed synthetic ServiceNow / ChromaDB
SQLite synthetic Jira / Teams / monitoring / audit history
```

The core package is framework-agnostic. Shared Pydantic domain types live in
`plm_commander/models.py`. FastAPI routes stay in `api/`, Streamlit state and
rendering stay in `ui/`, and the shared entry point remains
`plm_commander/services/orchestrator.py`.

The Streamlit workspace consolidates the application into seven enterprise
sections: Overview, Incident Management, AI Investigation, Resolution Center,
Integrations & MCP, Analytics and Settings. Existing page routes are retained
as aliases so bookmarks and UI handoffs continue to work.

## Agentic RAG workflow

The existing heading-aware chunking, overlapping chunks, ChromaDB collection,
MiniLM ONNX embeddings and deterministic fallback embeddings are reused.

The knowledge agent performs a bounded iterative workflow:

1. Generate a context-aware query from incident details and the detected error
   signature.
2. Select relevant knowledge sources:
   runbooks, SOPs, historical tickets, Teams history and engineer notes.
3. Apply metadata filters for incident, category, PLM module, priority and
   error signature.
4. Retrieve semantically from ChromaDB.
5. Evaluate evidence using semantic similarity and lexical overlap.
6. Remove duplicate and irrelevant documents.
7. Rewrite the query when evidence is insufficient.
8. Stop after a sufficient result or at the maximum of three attempts.
9. Attribute validated evidence to its real source and similarity score.
10. Return an explicit insufficient-evidence response when validation fails.

The default reasoning provider is `DeterministicReasoningProvider`. It performs
offline, deterministic evidence summarisation. It does **not** claim to be an
LLM. A future real reasoning provider can implement the
`ReasoningProvider` protocol without changing the agent contract.

## MCP architecture

The official Python MCP SDK (`mcp==2.3.0`) is used for three independent local
stdio servers. `plm_commander/mcp/manager.py` launches and discovers actual
server tools, validates JSON-schema arguments, invokes allowlisted tools,
records the results of executions in SQLite, applies bounded retries and
timeouts, and closes transports. Optional Streamable HTTP endpoints can be
configured for separately deployed synthetic services. A server is shown as
connected only after the MCP client has connected and discovered its tools.
The Commander uses MCP for ServiceNow, knowledge retrieval, application logs,
monitoring evidence, and patch-back. Jira, Teams, metrics, and audit history
are synthetic local integrations; no external credentials or services are
used.

### ServiceNow MCP server

File: `plm_commander/mcp_servers/servicenow_server.py`

| Tool | Purpose |
|------|---------|
| `get_incident` | Read one mock incident |
| `list_incidents` | List the mock incident queue |
| `update_incident` | Update an incident through the shared backend |
| `add_work_notes` | Append a work note |
| `assign_incident` | Assign an incident group and engineer |
| `update_incident_state` | Update a validated incident state |
| `submit_approval` | Persist an explicit approve/reject decision |
| `create_incident` | Create an incident in synthetic ServiceNow |
| `get_incident_history` | Retrieve persisted state and work-note history |

### Knowledge MCP server

File: `plm_commander/mcp_servers/knowledge_server.py`

| Tool | Purpose |
|------|---------|
| `search_knowledge` | Search per-incident ChromaDB knowledge |
| `retrieve_runbook` | Retrieve incident-specific runbook chunks |
| `search_historical_tickets` | Search incident-specific historical tickets |
| `search_sops` | Search incident-specific SOPs |
| `get_document_metadata` | Return source metadata for an incident document |

### PLM Operations MCP server

File: `plm_commander/mcp_servers/plm_operations_server.py`

| Tool | Purpose |
|------|---------|
| `analyze_application_logs` | Parse the incident-specific log |
| `get_plm_system_status` | Derive PLM health from persisted incident monitoring metrics |
| `search_related_incidents` | Search the mock incident queue |
| `create_mock_jira_ticket` | Compatibility tool that creates a linked SQLite Jira issue |
| `send_mock_teams_notification` | Compatibility tool that records an incident-linked notification |
| `execute_mock_remediation` | Execute an allowlisted mock remediation |
| `create_synthetic_jira_issue` | Create or retrieve a linked `SUP-2500`-style issue |
| `get_synthetic_jira_issue` | Retrieve a synthetic issue |
| `update_synthetic_jira_issue` | Update issue priority and status |
| `add_synthetic_jira_comment` | Add an issue comment |
| `assign_synthetic_jira_issue` | Assign a synthetic engineer |
| `get_synthetic_jira_history` | Retrieve issue changes and comments |
| `create_synthetic_teams_channel` | Create an incident-linked channel |
| `send_synthetic_incident_notification` | Notify using stored incident state and analysis |
| `generate_synthetic_escalation_notification` | Record an escalation notification |
| `simulate_synthetic_engineer_response` | Store a deterministic engineer acknowledgement |
| `get_synthetic_teams_messages` | Retrieve messages for an incident |
| `get_monitoring_diagnostics` | Retrieve incident-linked metrics and alerts |

The synthetic database defaults to `data/integrations/synthetic.sqlite3` and
stores incident snapshots, Jira issues and comments, Teams channels and
messages, monitoring metrics and events, MCP execution results, and audit
records. The original JSON ServiceNow store remains supported and is mirrored
into SQLite as it changes. Seeds are idempotent; demo reset restores the
incident fixture set and clears generated integration/history records.

The MCP manager uses an allowlist. There is no arbitrary shell execution.
Remediation accepts an existing recommendation action and requires explicit
approval. Jira issues are created when verification escalates an incident;
successful resolutions do not get an unnecessary issue. Teams notifications
reflect the final incident analysis and status.

### Integration configuration

All settings use the `PLM_` prefix and can be set in `.env` or the deployment
environment. Defaults use three local stdio processes:

```env
PLM_MCP_ENABLED=true
PLM_MCP_TIMEOUT_SECONDS=10
PLM_MCP_RETRY_ATTEMPTS=2
PLM_SYNTHETIC_DB_PATH=data/integrations/synthetic.sqlite3
```

For separately deployed **synthetic** services, an MCP URL may be provided for
any server; blank URLs keep the stdio default:

```env
PLM_MCP_SERVICENOW_URL=
PLM_MCP_KNOWLEDGE_URL=
PLM_MCP_PLM_OPERATIONS_URL=
```

The Integrations & MCP dashboard's **Test Connections** button performs MCP
tool calls; **Refresh Status** performs live MCP connection/tool discovery.
Jira and Teams are explicitly labelled simulated, while unavailable MCP
servers are shown as disconnected or error.

### Deterministic scenarios

| Incident | Diagnostic finding | Expected outcome |
|----------|--------------------|------------------|
| `INC0012345` | CATIA check-in blocked by ENOVIA connector timeout | Resolved |
| `INC0012356` | PLM worker CPU saturation during synthetic batch work | Resolved |
| `INC0012350` | Database connection pool exhaustion | Resolved |
| `INC0012357` | PLM application service health check remains unavailable | Escalated |
| `INC0012346` | Authentication credential mismatch/account lockout | Resolved |

Each scenario includes its own ServiceNow fixture, application log, and
incident-scoped knowledge package. The corresponding SQLite monitoring
diagnostics and verification result are deterministic; the shared service
outage intentionally follows an escalation path.

## Human approval lifecycle

```text
Recommendation Generated
→ Awaiting Engineer Approval
→ Approved / Rejected
→ Mock Remediation Executed
→ Verification
→ Resolved / Escalated
```

Approval decisions and remediation results are stored on the shared mock
incident. Rejection does not execute remediation and escalates the incident.
Remediation failure or failed verification also escalates rather than falsely
marking the incident resolved.

## Installation

`requirements.txt` pins `tokenizers==0.22.1` because ChromaDB's ONNX MiniLM
embedding path depends on `Tokenizer.enable_truncation()`, which Tokenizers 1.x
removed. This dependency set has been tested on Python 3.14; a Python 3.12
downgrade is not required for this issue.

### GitHub Codespaces

```bash
python -m pip install -r requirements.txt
cp .env.example .env
python run_cli.py --seed
python -m streamlit run ui/app.py
```

### Windows PowerShell

```powershell
py -m pip install -r requirements.txt
Copy-Item .env.example .env
py run_cli.py --seed
```

The default embedding backend is MiniLM ONNX and may download the model. For
offline or restricted environments, set:

```env
PLM_EMBEDDING_BACKEND=fallback
```

The fallback is a deterministic lexical hashing embedder. No API key or real
reasoning LLM is required.

### Streamlit Cloud note

The project has no paid or credentialed integration requirements and runs with
the same SQLite-backed synthetic services on Streamlit Cloud. SQLite and the
existing ServiceNow JSON store are local files: their persistence depends on
the hosting filesystem surviving restarts and deployments. Streamlit Cloud's
ephemeral filesystem is not a shared durable database across replicas, so use
the demo reset after a fresh deployment; no external database is configured.

## Startup commands

### GitHub Codespaces

```bash
# API
python -m uvicorn api.main:app --reload

# Streamlit dashboard
python -m streamlit run ui/app.py

# Analyze one incident
python run_cli.py INC0012345

# Seed mock ServiceNow
python run_cli.py --seed
```

Run the test suite with:

```bash
python -m pytest -q
```

### Windows PowerShell

```powershell
# API
py -m uvicorn api.main:app --reload

# Streamlit dashboard
py -m streamlit run ui/app.py

# Analyze one incident
py run_cli.py INC0012345

# Seed mock ServiceNow
py run_cli.py --seed
```

The API docs are available at `http://localhost:8000/docs`. The dashboard is
available at `http://localhost:8501`.

## Configuration

Copy `.env.example` to `.env`. All settings use the `PLM_` prefix.

| Variable | Default | Meaning |
|----------|---------|---------|
| `PLM_EMBEDDING_BACKEND` | `real` | `real` MiniLM ONNX or `fallback` offline hash embeddings |
| `PLM_REASONING_BACKEND` | `mock` | Deterministic offline evidence summarisation |
| `PLM_AUTOMATION_ENABLED` | `true` | Enables mock remediation |
| `PLM_AUTO_PATCH_SERVICENOW` | `true` | Writes AI analysis back to mock ServiceNow |
| `PLM_MCP_ENABLED` | `false` when absent | Enable MCP-backed Commander orchestration |
| `PLM_MCP_SERVER_COMMAND` | current Python executable | Optional MCP stdio subprocess command |
| `PLM_MCP_APPROVAL_REQUIRED` | `true` | Pause before mock remediation |
| `PLM_MCP_TIMEOUT_SECONDS` | `10` | MCP tool timeout |
| `PLM_MCP_RETRY_ATTEMPTS` | `2` | Retry count after a failed MCP call |
| `PLM_MCP_RETRY_DELAY_SECONDS` | `0.2` | Delay between MCP retries |
| `PLM_MCP_SERVICENOW_URL` | blank | Optional synthetic ServiceNow Streamable HTTP endpoint |
| `PLM_MCP_KNOWLEDGE_URL` | blank | Optional synthetic Knowledge Streamable HTTP endpoint |
| `PLM_MCP_PLM_OPERATIONS_URL` | blank | Optional synthetic Operations Streamable HTTP endpoint |
| `PLM_SYNTHETIC_DB_PATH` | `data/integrations/synthetic.sqlite3` | SQLite integration store |
| `PLM_CHUNK_SIZE` | `512` | RAG chunk size |
| `PLM_CHUNK_OVERLAP` | `64` | RAG overlap |
| `PLM_TOP_K` | `5` | Default vector-store result count |
| `PLM_LOG_LEVEL` | `INFO` | Application log level |

When `PLM_MCP_ENABLED=false`, the existing direct pipeline remains the default.
When enabled, the Commander fetches incidents, logs, knowledge and patch-back
through local MCP servers. `.env.example` enables MCP for development, while
an absent setting defaults to disabled.

### Streamlit Cloud configuration

Streamlit Cloud does not automatically read the repository `.env` file. Add
this to the app's **Settings > Secrets** configuration:

```toml
PLM_MCP_ENABLED = "true"
PLM_MCP_APPROVAL_REQUIRED = "true"
PLM_MCP_TIMEOUT_SECONDS = "10"
PLM_MCP_RETRY_ATTEMPTS = "2"
PLM_MCP_RETRY_DELAY_SECONDS = "0.2"
```

The app also accepts a nested `[PLM]` table, for example:

```toml
[PLM]
MCP_ENABLED = "true"
MCP_APPROVAL_REQUIRED = "true"
```

Deployment environment variables can instead set the same `PLM_` names.
Restart the Streamlit app after changing Secrets or deployment variables.

## MCP testing

Run all MCP server, manager and orchestration tests:

```bash
python -m pytest -q tests/test_mcp_servers.py tests/test_mcp_manager.py tests/test_mcp_orchestrator.py
```

Test each server independently:

```bash
python -m pytest -q tests/test_mcp_servers.py::test_servicenow_mcp_tools_discover_and_update
python -m pytest -q tests/test_mcp_servers.py::test_knowledge_mcp_searches_existing_index
python -m pytest -q tests/test_mcp_servers.py::test_plm_operations_mcp_logs_status_and_approval_gate
```

The MCP Operations Console uses local stdio connections for live discovery,
shows each tool's discovered description and input schema, and provides a
schema-driven Playground. **Test Connections** performs actual read-only MCP
probes and records their results. Write tools require a recorded approval;
restricted operations require an additional typed confirmation. Approval names
are self-reported because the demo has no enterprise identity provider.
Execution History reads persisted SQLite records, and agent attribution is
stored with each new call. Legacy records without caller metadata remain
unattributed rather than being guessed.

## MCP troubleshooting

- Confirm `PLM_MCP_ENABLED=true` in `.env`, then restart the API or Streamlit
  process. Environment variables take precedence over `.env`.
- Confirm `python -m pip install -r requirements.txt` completed and
  `mcp==2.3.0` is installed.
- If a server reports `Error`, inspect the terminal for its subprocess error.
  The manager launches `plm_commander.mcp_servers.*` modules through stdio.
- If knowledge search fails, use `PLM_EMBEDDING_BACKEND=fallback` for an
  offline deterministic index. No paid API key is required.
- If remediation is rejected, check `PLM_MCP_APPROVAL_REQUIRED` and the
  explicit approval decision. The mock executor never runs shell commands.
- Run `python -m pytest -q tests/test_mcp_manager.py` to isolate connection,
  timeout, retry and argument-validation failures.

## Dashboard

The existing Streamlit structure and styling are preserved. Added views include:

- **Human Approval** — approval status, selected action, decision reason,
  remediation status and backend incident state.
- **MCP Operations** — server health, discovered tools and invocation history.
- Existing Knowledge Retrieval now displays RAG attempts, rewritten queries,
  validated evidence and source attribution.
- Existing Live Execution now displays agent decisions and explanations.
- Existing Verification and ServiceNow Update views display synchronization
  status from the shared mock backend.

All dashboard incident state, work notes, assignment details, AI analysis,
approval and remediation outcomes are read from the shared backend.

## API

Existing endpoints remain available:

| Endpoint | Description |
|----------|-------------|
| `GET /api/health` | App health and RAG statistics |
| `GET /api/incidents` | List incidents |
| `GET /api/incidents/{number}` | Get one incident |
| `POST /api/incidents/{number}/analyze` | Run the pipeline |
| `GET /api/incidents/{number}/timeline` | Timeline events |
| `GET /api/incidents/{number}/rca` | RCA report and analysis |
| `GET /api/incidents/{number}/rca/download` | Download RCA markdown |
| `GET /api/dashboard` | Dashboard analytics |

New endpoints:

| Endpoint | Description |
|----------|-------------|
| `GET /api/mcp/health` | MCP server connection status |
| `GET /api/mcp/tools` | Discovered MCP tools and schemas |
| `GET /api/agent/history` | Stored agent execution history |
| `GET /api/incidents/{number}/agent/history` | Incident execution history |
| `GET /api/incidents/{number}/rag/history` | Agentic RAG attempts and evidence |
| `POST /api/incidents/{number}/approval` | Approve or reject remediation |
| `POST /api/incidents/{number}/remediation` | Execute approved mock remediation |
| `GET /api/incidents/{number}/verification` | Verification and lifecycle result |

## Testing

Run the complete suite:

```bash
python -m pytest -q
```

Focused tests:

```bash
python -m pytest -q tests/test_agentic_rag.py
python -m pytest -q tests/test_mcp_manager.py
python -m pytest -q tests/test_mcp_servers.py
python -m pytest -q tests/test_mcp_orchestrator.py
python -m pytest -q tests/test_e2e_agentic.py
python -m pytest -q tests/test_api.py
```

The suite uses temporary directories, fallback embeddings and isolated mock
ServiceNow fixtures. It covers:

- Agentic RAG rewriting, deduplication and three-attempt bounds
- Missing and irrelevant knowledge
- MCP discovery, invocation, validation, failure and retry
- Approval, rejection and remediation failure
- Verification failure and escalation
- Shared backend synchronization
- Complete end-to-end incident resolution

## Project layout

```text
api/                         FastAPI app, schemas and routes
plm_commander/
  agents/                    Specialized agents and Commander
  mcp/                       MCP manager and stdio configuration
  mcp_servers/               Three independent local MCP servers
  rag/                       Chunking, embeddings, ChromaDB and Agentic RAG
  servicenow/                Protocol and mock ServiceNow backend
  services/                  Orchestrator, analytics and mock operations
  models.py                  Shared Pydantic domain models
ui/                          Streamlit dashboard and views
data/                        Mock incidents, logs and knowledge packages
tests/                       Unit, integration and E2E tests
run_cli.py                   CLI entry point
```

## Known limitations

- The default reasoning provider is deterministic mock logic, not an LLM.
- MCP orchestration is opt-in and currently uses local stdio servers.
- The mock ServiceNow store is JSON-backed and process-synchronized by file
  refresh, not a production database.
- Remediation is simulated and approval-gated; it never touches a real PLM
  system.
- Verification uses deterministic mock system status derived from incident
  fixtures.
- The API stores in-process analysis history; it is not durable across restarts.
- The dashboard and API are not production authentication/authorization
  surfaces.

## Production roadmap

- Replace mock ServiceNow with a real `ServiceNowBackend` implementation.
- Add a real reasoning-provider adapter with explicit API-key configuration.
- Add durable agent/RAG history storage.
- Add authenticated, role-based human approval.
- Add asynchronous job execution and WebSocket/SSE event streaming.
- Add deployment-ready MCP transports and server lifecycle supervision.
- Replace mock Jira, Teams and Email integrations with real clients.
