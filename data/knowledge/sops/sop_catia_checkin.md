# SOP: CATIA Check-in Failure Troubleshooting

## Purpose
Standard operating procedure for L1/L2 engineers when a CATIA check-in to
3DEXPERIENCE fails.

## Procedure
1. Reproduce the failure and capture the exact error text.
2. Run a PLM Commander incident analysis.
3. Review knowledge retrieval results for similar resolved incidents.
4. Validate the recommended remediation with the on-call engineer.
5. Apply the remediation (restart connector / clear cache / verify DB).
6. Verify a test check-in succeeds.
7. Document the resolution and generate an RCA report.

## Time Targets
- L1 triage: within 15 minutes.
- Recommended first action: restart the ENOVIA Connector.

## Recurring Problem
If more than 3 check-in timeout incidents occur in a rolling week, create a
problem record and involve the PLM Infrastructure team for connection pool
tuning.