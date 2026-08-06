# SOP: ENOVIA Login Failure Troubleshooting

## Purpose
Standard operating procedure when a user cannot log in to the ENOVIA
3DEXPERIENCE platform.

## Procedure
1. Confirm the exact error and whether the account is locked.
2. Run a PLM Commander incident analysis.
3. Check the authentication service logs for lockout / IdP rejection entries.
4. Validate the recommended remediation (password reset / SSO check).
5. Apply the remediation and verify the user can log in.
6. Generate an RCA report and update the ServiceNow incident.

## Time Targets
- L1 triage: within 15 minutes.

## Recurring Problem
If multiple users report login failures, escalate to the identity team as a
service-wide issue.