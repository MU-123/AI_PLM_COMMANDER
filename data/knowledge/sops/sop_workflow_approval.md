# SOP: Workflow Approval Failure Handling

## Purpose
Standard operating procedure when a change action approval workflow fails.

## Procedure
1. Capture the failing node and workflow error.
2. Run a PLM Commander incident analysis.
3. Inspect the workflow routing configuration in the logs and workflow editor.
4. Validate the recommended remediation (fix routing / restart engine).
5. Apply the remediation and retry the approval.
6. Generate an RCA report and update the ServiceNow incident.

## Time Targets
- L2 triage: within 60 minutes.