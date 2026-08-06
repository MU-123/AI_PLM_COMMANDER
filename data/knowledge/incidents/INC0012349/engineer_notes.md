# Engineer Notes - INC0012349

## Notes
- Approval stalled at the Reviewer node because the routing transition was absent from the workflow definition.
- Stuck tasks inherit the state of the node; fix the routing equation, not the task.
- Always dump the workflow route config before restarting the engine to preserve evidence.
- Re-assigned approver must exist in the active user/role model or the retry will fail again.

## Known Fixes

1. `mql list route <routeid>` - Inspect current routing rules for the Reviewer node to locate the missing transition.
2. `systemctl restart enovia-workflow-engine` - Reload the corrected routing configuration into the running engine.
3. `mql reassign task <taskid> --to <user>` - Re-assign the task to an available approver and retry.