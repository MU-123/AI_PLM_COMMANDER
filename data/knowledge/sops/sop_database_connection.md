# SOP: Database Connection Timeout Handling

## Purpose
Standard operating procedure when ENOVIA reports database connection timeouts.

## Procedure
1. Capture the database error and affected operations.
2. Run a PLM Commander incident analysis.
3. Check connection pool utilisation in the application logs.
4. Validate the recommended remediation (increase pool / restart app).
5. Apply the remediation and verify operations recover.
6. Generate an RCA report and update the ServiceNow incident.

## Time Targets
- L2 triage: within 30 minutes.

## Recurring Problem
Repeated pool exhaustion should be raised with the DBA team.