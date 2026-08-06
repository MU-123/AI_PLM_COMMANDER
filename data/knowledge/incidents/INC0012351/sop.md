# INC0012351 — SOP: PLM Sync Failure

## Purpose
Standard procedure for diagnosing and restoring failing PLM data synchronization jobs between the engineering and manufacturing environments.

## Procedure
1. Acknowledge the alert and check the job scheduler for the failed run.
2. Isolate the failure phase: connection vs. data transfer.
3. Test source and target endpoint reachability.
4. Inspect firewall rules specific to the sync service.
5. Restart the job only after connectivity is confirmed.
6. Verify the full sync completes and logs show no errors.

## Time Targets
- Initial triage: 15 minutes
- Endpoint/firewall diagnosis: 30 minutes
- Job restored: 1 hour
- Full backfill sync complete: 4 hours

## Recurring Problem
If the same firewall rule-change recurs, the root cause is a missing change-control gate on the sync port. Enforce reachability monitoring to catch this before it impacts the schedule.