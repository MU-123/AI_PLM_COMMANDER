# SOP: License Server Outage Handling

## Purpose
Standard operating procedure when CATIA/SIMULIA licenses cannot be obtained.

## Procedure
1. Confirm the license checkout error and affected user count.
2. Run a PLM Commander incident analysis.
3. Check the license server service status and pool utilisation.
4. Validate the recommended remediation (restart lmgrd / check pool).
5. Apply the remediation and verify a license checkout succeeds.
6. Generate an RCA report and update the ServiceNow incident.

## Time Targets
- P1 response: within 15 minutes; service restoration as soon as possible.

## Recurring Problem
Frequent license exhaustion warrants a license capacity review.