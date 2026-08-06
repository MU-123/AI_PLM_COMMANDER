# Runbook: Database Connection Timeout

## Symptom
ENOVIA / 3DEXPERIENCE services intermittently report "Connection timeout while
accessing database" during check-in, search or publish operations. Driver
connection pool exhaustion suspected.

## Affected Components
- ENOVIA application service (enovia-app)
- Database driver / connection pool
- Underlying database server

## Steps to Resolve
1. Verify database connectivity and server load.
   `enovia-ctl db check`
2. Inspect the current connection pool utilisation in the app logs.
3. Increase the connection pool max size in the data source configuration.
4. Restart the ENOVIA application service to reset the pool.
   `systemctl restart enovia-app`
5. Check for long-running queries causing pool saturation.

## Escalation
If the database server itself is slow or hitting resource limits, engage the
DBA team.

## Preventions
- Enable pool health checks and connection leak detection.
- Monitor pool usage and alert above 85%.