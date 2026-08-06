"""PLM Commander CLI runner.

Usage:
    python run_cli.py INC0012345          # run the full pipeline
    python run_cli.py --seed              # seed mock ServiceNow only
    python run_cli.py --list              # list incidents
    python run_cli.py INC0012345 --no-patch  # analyze without SN patch-back
"""

from __future__ import annotations

import argparse
import json
import sys

from loguru import logger

from plm_commander import configure_logging
from plm_commander.config import settings
from plm_commander.servicenow.seed import seed
from plm_commander.services.orchestrator import Orchestrator


def _print_incident_table(orch: Orchestrator) -> None:
    rows = orch.incidents()
    print(f"{'Number':<12}{'Priority':<9}{'State':<12}Title")
    print("-" * 70)
    for i in rows:
        print(f"{i.number:<12}{i.priority.value:<9}{i.state.value:<12}{i.title}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="plm-commander", description="PLM Commander AI Copilot (mock)")
    parser.add_argument("incident", nargs="?", default=None, help="Incident number to analyze")
    parser.add_argument("--seed", action="store_true", help="Seed mock ServiceNow data")
    parser.add_argument("--list", action="store_true", help="List incidents")
    parser.add_argument("--no-patch", action="store_true", help="Do not update ServiceNow")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    args = parser.parse_args(argv)

    configure_logging(level=settings.log_level)
    orch = Orchestrator()

    if args.seed:
        created = seed(orch.commander.service_now)
        print(f"Seeded {len(created)} incident(s).")
        return 0

    if args.list:
        _print_incident_table(orch)
        return 0

    if not args.incident:
        parser.print_help()
        return 1

    if args.no_patch:
        settings.auto_patch_servicenow = False

    logger.info("Analyzing {}", args.incident)
    try:
        result = orch.analyze(args.incident)
    except KeyError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result.model_dump(mode="json"), indent=2, ensure_ascii=False))
        return 0

    print(f"\n=== RCA Report - {result.report.incident_number} ===")
    print(result.report.to_markdown())
    print("\n=== Timeline ===")
    for ev in result.timeline:
        print(f"  [{ev['agent']:>20}] {ev['status']:<9} {ev['message']}")
    print(f"\nCompleted in {result.duration_seconds:.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())