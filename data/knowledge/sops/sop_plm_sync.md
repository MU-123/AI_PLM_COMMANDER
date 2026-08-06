# SOP: PLM Sync Failure Handling

## Purpose
Standard operating procedure when a PLM synchronization job fails.

## Procedure
1. Capture the sync job error and affected environments.
2. Run a PLM Commander incident analysis.
3. Check endpoint reachability and firewall rules.
4. Validate the recommended remediation (restart job / fix network).
5. Apply the remediation and re-run the job.
6. Generate an RCA report and update the ServiceNow incident.

## Time Targets
- L2 triage: within 60 minutes (scheduled jobs tolerated).