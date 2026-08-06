# Incident Chat - Workflow Approval Failed (INC0012349)

**Hannah:** Rising. The Reviewer node on change order ECO-7741 won't advance. Anybody seen that this week?
**Dmitri:** I'm on it. Checked the routing config for that node — the transition to the next state is missing, the rule is empty.
**Chloe:** That matches. No routing action set means the engine can't pick the next approver. Recommend restart the workflow engine service after we patch the rule.
**Hannah:** Dmitri, did you re-assign the approver? The current assignee is also on PTO.
**Dmitri:** Done. Re-assigned to Lucas and re-triggered the task after restarting the engine.
**Chloe:** Verified — ECO-7741 advanced to the Released state. Routing config updated. Thanks both.