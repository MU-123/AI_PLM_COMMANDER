# CATIA Check-in Failed - SOP

## Purpose
Standard operating procedure for restoring model check-in to 3DEXPERIENCE when the enovia-connector
fails with a connection timeout while accessing ENOVIA. This applies to any stalled CATIA submission.

## Procedure
- Log into the CM server and check the connector service state.
- Restart the enovia-connector service to break the stale connection pool.
- Clear the connector local cache to drop reused stale descriptors.
- Test the database link to the ENOVIA data source and confirm it responds.
- Ask the designer to retry the check-in and validate the model lands in the vault.

## Time Targets
- First restart attempt: within 10 minutes of the report.
- Cache clear and connectivity check: within 25 minutes.
- Full restoration target: under 40 minutes from ticket creation.

## Recurring Problem
This connector pool issue reappears after each nightly deployment. Recommend scheduling a proactive connector
restart, raising the pool size in configuration, and adding a synthetic check-in probe to signal staleness early.