# Runbook: ENOVIA Connection Timeout (Check-in)

## Symptom
Users report an error similar to "Connection timeout while accessing ENOVIA"
when checking in CATIA models to 3DEXPERIENCE. The error may also appear as
"cannot reach ENOVIA" or slow QueryService responses exceeding 2000ms.

## Affected Components
- ENOVIA Connector service (enovia-connector)
- PLM Orchestrator / transport layer
- 3DEXPERIENCE platform session service

## Steps to Resolve
1. Verify the ENOVIA Connector service is running.
   `systemctl status enovia-connector`
2. Restart the ENOVIA Connector service to clear stale connection pools.
   `systemctl restart enovia-connector`
3. Clear the connector local cache and restart the CATIA V5 client.
4. Verify database and schema connectivity for the ENOVIA data source.
5. Check the network link and firewall between the connector and ENOVIA FCS.
6. Confirm the service account credentials are still valid.

## Escalation
If timeouts persist after a connector restart and cache clear, escalate to the
PLM Infrastructure L2 team with the latest log excerpt.

## Preventions
- Increase connect timeout policy on the connector.
- Enable connection pool health checks and auto-recovery.
