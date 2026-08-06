# SOP: BOM Import Failure Handling

## Purpose
Standard operating procedure when a BOM import to ENOVIA fails.

## Procedure
1. Capture the failing row and import error.
2. Run a PLM Commander incident analysis.
3. Identify the invalid data in the source file.
4. Validate the recommended remediation (correct data / fix mapping).
5. Apply the remediation and re-run the import.
6. Generate an RCA report and update the ServiceNow incident.

## Time Targets
- L2 triage: within 60 minutes.