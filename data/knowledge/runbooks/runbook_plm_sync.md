# Runbook: PLM Sync Failure

## Symptom
Scheduled PLM data synchronization jobs between engineering and manufacturing
environments fail with "Synchronization failed: target endpoint unreachable".

## Affected Components
- Sync service / agent (sync-agent)
- Source and target endpoints (eng / mfg environments)
- Network / firewall rules

## Steps to Resolve
1. Restart the failed sync job.
   `enovia-ctl sync run --job SYNC-xxx`
2. Verify source and target endpoint reachability.
   `ping eng-mfg-sync` and test the target port.
3. Check firewall rules for the sync service ports.
4. Verify certificates / credentials for the sync connection.
5. Re-run the job and monitor the transfer log.

## Preventions
- Alert on sync job failures.
- Document expected firewall rules for the sync endpoints.