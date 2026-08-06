# CATIA Check-in Failed - Runbook

## Symptom
A user on the design floor opens the check-in dialog for a CATIA model and the operation hangs before returning
"Bad Request" style messaging. The actual failure reported is a connection timeout while accessing the ENOVIA
data source during the check-in handshake. The designer sees the submission stall, then an error toast appears
and the model never leaves the local working area.

## Affected Components
- enovia-connector service (primary)
- Database connectivity layer used by the ENOVIA data source
- CATIA integration client on the affected workstation

## Steps to Resolve
1. Restart the ENOVIA Connector service to purge the stale connection pool:
   `Restart-Service -Name "EnoviaConnector"`
2. Clear the connector's local cache so no stale descriptors are reused:
   `Remove-Item "$env:ProgramData\Enovia\Connector\cache\*" -Force -Recurse`
3. Verify database connectivity to the ENOVIA data source:
   `Test-NetConnection -ComputerName "enovia-datasource" -Port 1521`

## Escalation
If the check-in still times out after all three steps, engage the PLM platform team on call. Capture the
connector event logs and the timestamped connection trace before hand-off.

## Preventons
Monitor the connector pool health metric and restart the service on a schedule during the low-usage window
to avoid the connection pool going stale between deployments.