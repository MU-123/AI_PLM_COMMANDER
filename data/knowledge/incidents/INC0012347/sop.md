# SOP: Large CATPart Upload Recovery

## Purpose
Restore reliable CAD file uploads into 3DSpace when transfer aborts due to exhausted upload temp quota on the file store.

## Procedure
1. Open a remote session to the StorageNode host.
2. Inspect upload temp usage and reclaim disk space by purging stale fragments.
3. Restart the upload worker service and clear the upload cache.
4. Trigger a fresh CATPart upload and confirm it completes end to end.
5. Record final disk headroom in the ticket before closing.

## Time Targets
- Triage / acknowledgement: 15 minutes
- Disk freed and first retry: 30 minutes
- Full resolution: 60 minutes

## Recurring Problem
Recurs when oversized CATPart batches exceed the temp partition. Recommend raising the temp spill size and adding an automated fragment purge job.