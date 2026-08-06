# SOP - Workflow Approval Failed

## Purpose
Restore normal advancement of engineering change workflow approvals that stall at the Reviewer approval node.

## Procedure
1. Confirm the affected change order and capture the stuck task/transition in the log.
2. Inspect the Reviewer node routing configuration; check for a missing or mis-mapped transition.
3. Apply or correct the routing rule in workflow configuration.
4. Restart the workflow engine service to reload routing definitions.
5. Re-assign the approver and re-trigger the task.
6. Verify the change order advances to the next state and log the outcome.

## Time Targets
- Initial diagnosis: within 15 minutes.
- Configuration fix applied: within 30 minutes.
- Full resolution and verification: within 2 hours.

## Recurring Problem
If approvals repeatedly stall at the same node, the routing config is likely incomplete. Add a permanent validation step to the workflow deployment checklist and notify the config team.