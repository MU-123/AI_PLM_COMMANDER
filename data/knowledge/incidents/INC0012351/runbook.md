# INC0012351 — PLM Sync Failure

## Symptom
Scheduled PLM data synchronization job between engineering and manufacturing environments is failing. The sync job exits with a connection timeout before transferring any data.

## Affected Components
- Engineering 3DEXPERIENCE sync service (source)
- Manufacturing 3DEXPERIENCE target endpoint
- Firewall rule set protecting the target sync port
- Shared sync job scheduler/queue

## Steps to Resolve
1. Confirm the sync job state: `jobutil list --name plm_eng_to_mfg`
2. Restart the failed job: `syncctl restart --job plm_eng_to_mfg`
3. Verify source endpoint reachability:
   `ping -t onprem-eng.plm.corp:8443`
4. Verify target endpoint reachability:
   `test-netconnection manu-sync.plm.corp -port 8443`
5. Check current firewall rules for the sync service:
   `netsh advfirewall firewall show rule name=PLM_SYNC_SVC`
6. Confirm the rule is still enabled and the port is open end-to-end.
7. If the rule changed, re-open the port and re-test reachability.
8. Restart the sync job once connectivity is confirmed.

## Escalation
Escalate to the Network Operations team if a firewall change is blocking the port, and to the PLM platform admin if the endpoint refuses connections after rules are verified.

## Prevention
- Add the sync port to a firewall change review checklist.
- Set up synthetic reachability monitoring with alerting on the target endpoint.