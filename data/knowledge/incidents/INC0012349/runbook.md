# Runbook - Workflow Approval Failed

## Symptom
- Engineering change workflow approval fails to advance past the Reviewer node.
- Tasks remain stuck in "Pending Approval" and no transition occurs.
- Users report the change order cannot progress to the next lifecycle state.

## Affected Components
- ENOVIA Workflow Engine Service
- Approval node routing configuration
- Reviewer approver role assignments
- Engineering change record / change order object

## Steps to Resolve
1. Verify the approval routing configuration for the Reviewer node:
   `mql set context ENOVIA ...` then `mql env` / inspect the route with `mql list route *`.
2. Audit the node definition with `mql print state ...` to confirm the Reviewer node has a valid routing action and condition.
3. Review node transitions in the workflow definition file for missing routing rules.
4. Restart the workflow engine service:
   `systemctl restart enovia-workflow-engine` (Linux) or `Restart-Service ENOVIAWorkflowEngine` (Windows).
5. Re-assign the approver via `mql reassign task <taskid> --to <user>`.
6. Retry the task immediately following re-assignment.

## Escalation
- If the node still will not route after config verification and service restart, escalate to the ENOVIA Workflow Platform team.
- Provide the change order id, affected node name, and recent workflow engine logs.

## Note
Do not force-advance the task manually; this hides the config gap and can corrupt the audit trail. Always fix the routing configuration before re-assigning.