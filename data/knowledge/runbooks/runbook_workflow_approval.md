# Runbook: Workflow Approval Failed

## Symptom
Engineering change / change action approval workflows fail to advance with
"Workflow approval failed: routing configuration missing for node X".

## Affected Components
- Workflow engine service (workflow-engine)
- Workflow routing / node configuration
- Change action definitions

## Steps to Resolve
1. Inspect the workflow definition for the failing node (e.g., Reviewer).
2. Verify the routing rule and next-node assignment exist for that node.
3. Correct the routing configuration in the workflow editor.
4. Restart the workflow engine service.
   `systemctl restart workflow-engine`
5. Re-assign the task to the approver and retry.

## Escalation
If routing configuration is complex, engage the process owner to review the
workflow template.

## Preventions
- Validate workflow templates at design time.
- Add tests for approval node routing.