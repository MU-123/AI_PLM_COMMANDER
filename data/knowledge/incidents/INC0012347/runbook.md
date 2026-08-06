# Runbook: CAD File Upload Failed

## Symptom
Uploading large CATPart files to 3DSpace fails mid-transfer. The transfer starts normally then stalls or aborts before completion, often at a consistent percentage.

## Affected Components
- 3DSpace file store / upload repository
- Upload worker service (StorageNode worker)
- NAS-backed temp spill partition

## Steps to Resolve
1. `df -h /dsp/data/upload_tmp` — confirm the upload temp mount is at 100%.
2. `find /dsp/data/upload_tmp -type f -mtime +2 -delete` to purge stale transfer fragments.
3. `systemctl status dsuploadworker` to verify the worker process is alive.
4. `systemctl restart dsuploadworker` to clear tranched in-flight upload handles.
5. `rm -rf /dsp/cache/* && du -sh /dsp/cache` to wipe and confirm the upload cache is empty.
6. Repeat the CATPart transfer from 3DSpace and monitor `/var/log/3ds/upload.log`.

## Escalation
Contact the Storage Ops team if the temp partition cannot be freed below 85% utilization.

## Senior escalation state
If the transfer still fails after cache clear, escalate to Senior Storage Engineer and disable upload throttling on the dynamic page quota.