"""Data-driven variance test.

Asserts the pipeline is truly per-incident: running two incidents that carry
different log files/expected outcomes must produce different log analysis,
root causes, top recommendations, RCA reports and (identical-size) timelines,
instead of replaying the same mock output.
"""

from __future__ import annotations

from plm_commander.agents.commander import Commander


def _analyze(seeded_service_now, vector_store, number):
    commander = Commander(
        service_now=seeded_service_now,
        store=vector_store,
        build_rag_index=False,
    )
    inc = seeded_service_now.get_incident(number)
    return commander.run_incident(inc)


def test_distinct_incidents_yield_distinct_pipeline_artifacts(seeded_service_now, vector_store):
    a = _analyze(seeded_service_now, vector_store, "INC0012345")
    b = _analyze(seeded_service_now, vector_store, "INC0012346")

    # distinct log sources drive the analysis
    assert a.incident.log_file != b.incident.log_file

    # distinct detected signature
    assert a.log_analysis.primary_error.error_type != b.log_analysis.primary_error.error_type

    # distinct evidence / summary text
    assert a.log_analysis.summary != b.log_analysis.summary

    # distinct root cause wording + confidence curve driven by each incident
    assert a.root_cause.cause != b.root_cause.cause
    assert a.root_cause.confidence > 0.8 and b.root_cause.confidence > 0.8

    # distinct top recommendation action
    assert a.resolution.recommendations[0].action != b.resolution.recommendations[0].action

    # distinct RCA narrative
    assert a.report.to_markdown() != b.report.to_markdown()

    # the incident is patched back with matching evidence
    updated = seeded_service_now.get_incident("INC0012345")
    assert updated.ai_analysis["root_cause"]["cause"] == a.root_cause.cause


def test_all_incidents_have_own_log_and_expected_outcome(seeded_service_now):
    from plm_commander.config import settings

    expected_pairs = {
        "INC0012345": "ENOVIA_CONNECTION_TIMEOUT",
        "INC0012346": "SESSION_AUTH",
        "INC0012347": "UPLOAD_FAILED",
        "INC0012348": "LICENSE_UNAVAILABLE",
        "INC0012349": "WORKFLOW_APPROVAL_FAILED",
        "INC0012350": "DB_CONNECTION_TIMEOUT",
        "INC0012351": "SYNC_FAILED",
        "INC0012352": "BOM_IMPORT_FAILED",
        "INC0012356": "HIGH_CPU_UTILIZATION",
        "INC0012357": "PLM_SERVICE_UNAVAILABLE",
    }
    for number, expected_error in expected_pairs.items():
        inc = seeded_service_now.get_incident(number)
        assert inc is not None
        log_path = settings.project_dir / "data" / "logs" / inc.log_file
        assert log_path.exists(), f"missing log {inc.log_file}"
        expected = inc.expected_root_cause
        assert expected and inc.expected_resolutions


def test_required_synthetic_scenarios_have_distinct_evidence(seeded_service_now):
    from plm_commander.config import settings
    from plm_commander.signatures import infer_error_signature

    scenarios = {
        "INC0012345": "ENOVIA_CONNECTION_TIMEOUT",
        "INC0012356": "HIGH_CPU_UTILIZATION",
        "INC0012350": "DB_CONNECTION_TIMEOUT",
        "INC0012357": "PLM_SERVICE_UNAVAILABLE",
        "INC0012346": "SESSION_AUTH",
    }
    for number, expected_signature in scenarios.items():
        incident = seeded_service_now.get_incident(number)
        assert incident is not None
        log_path = settings.project_dir / "data" / "logs" / incident.log_file
        assert log_path.exists()
        assert infer_error_signature(log_path.read_text(encoding="utf-8")) == (
            expected_signature
        )
        knowledge_path = (
            settings.knowledge_dir / "incidents" / number / "runbook.md"
        )
        assert knowledge_path.exists()
        assert incident.expected_root_cause
        assert incident.expected_resolutions
        assert incident.expected_outcome in {"Resolved", "Escalated"}


def test_cpu_and_service_outage_scenarios_follow_distinct_outcomes(
    seeded_service_now, vector_store
):
    cpu = _analyze(seeded_service_now, vector_store, "INC0012356")
    outage = _analyze(seeded_service_now, vector_store, "INC0012357")

    assert cpu.verification.is_resolved is True
    assert "CPU saturation" in cpu.root_cause.cause
    assert outage.verification.is_resolved is False
    assert "application service" in outage.root_cause.cause
    assert outage.escalation.recommended_team == "PLM Operations"


def test_incident_subset_is_complete_and_unique(seeded_service_now):
    incidents = [
        seeded_service_now.get_incident(f"INC001{str(i).zfill(4)}")
        for i in range(2345, 2353)
    ]
    assert all(i is not None for i in incidents)
    assert len({i.number for i in incidents}) == 8
    assert len({i.title for i in incidents}) == 8
    assert len({i.log_file for i in incidents}) == 8


def test_each_incident_has_own_unique_knowledge_package():
    """Every incident owns a distinct package: runbook/sop/teams/notes/tickets.

    Runbook text, Teams speakers and historical ticket numbers must never be
    reused across incidents (per the "no shared knowledge" requirement).
    """
    import json
    from pathlib import Path

    base = Path("data") / "knowledge" / "incidents"
    numbers = [f"INC001{i}" for i in range(2345, 2353)]

    assert all((base / n / "runbook.md").exists() for n in numbers)
    assert all((base / n / "sop.md").exists() for n in numbers)
    assert all((base / n / "teams.md").exists() for n in numbers)
    assert all((base / n / "engineer_notes.md").exists() for n in numbers)
    assert all((base / n / "historical_tickets.json").exists() for n in numbers)

    runbooks = {(base / n / "runbook.md").read_text(encoding="utf-8") for n in numbers}
    sops = {(base / n / "sop.md").read_text(encoding="utf-8") for n in numbers}
    notes = {(base / n / "engineer_notes.md").read_text(encoding="utf-8") for n in numbers}
    teams = {(base / n / "teams.md").read_text(encoding="utf-8") for n in numbers}
    assert len(runbooks) == 8, "a runbook is reused across unrelated incidents"
    assert len(sops) == 8, "an SOP is reused across unrelated incidents"
    assert len(notes) == 8, "engineer notes are reused across incidents"
    assert len(teams) == 8, "a Teams conversation is reused across incidents"

    # each incident has its own distinct historical ticket numbers
    ticket_ids = []
    for n in numbers:
        ids = [t["number"] for t in json.loads((base / n / "historical_tickets.json").read_text(encoding="utf-8"))]
        assert ids, f"no historical tickets for {n}"
        ticket_ids.extend(ids)
    assert len(set(ticket_ids)) == len(ticket_ids), "historical ticket numbers collide"

    # Teams chatter differs per incident
    chats = [(base / n / "teams.md").read_text(encoding="utf-8") for n in numbers]
    first_lines = {c.splitlines()[0] if c.splitlines() else "" for c in chats}
    assert len(first_lines) == 8, "Teams conversations start identically across incidents"


def test_distinct_incidents_retrieve_their_own_knowledge(seeded_service_now, vector_store):
    from plm_commander.agents.knowledge_rag import KnowledgeRagAgent
    from plm_commander.models import AnalysisResult, LogAnalysisResult, LogEvidence

    def get_teams(number):
        inc = seeded_service_now.get_incident(number)
        ctx = AnalysisResult(
            incident=inc,
            log_analysis=LogAnalysisResult(
                primary_error=LogEvidence(line="x", error_type="X", count=1)
            ),
        )
        KnowledgeRagAgent(store=vector_store).run(ctx)
        assert ctx.knowledge.hits, f"no retrieved knowledge for {number}"
        assert all(h.incident == number for h in ctx.knowledge.hits)
        return [h.snippet for h in ctx.knowledge.hits if h.source_type.value == "teams_history"]

    teams_a = get_teams("INC0012348")
    teams_b = get_teams("INC0012351")
    assert teams_a and teams_b
    assert teams_a != teams_b