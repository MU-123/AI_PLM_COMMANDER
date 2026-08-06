# Runbook - Database Connection Timeout

## Symptom
- ENOVIA application reports database connection timeouts during normal operations.
- Users see "Connection timed out" errors when opening or saving objects.
- Error logs show `db.connection.timeout` and pool exhaustion messages.

## Affected Components
- ENOVIA application service
- Oracle / SQL database server
- Connection pool configuration
- Network path between app server and database

## Steps to Resolve
1. Check database connectivity and load:
   `sqlplus -L user/pass@dbhost:1521/service` then review `v$sysstat` and `v$session` for active sessions.
2. Verify current pool usage in ENOVIA config (pool size, max connections) and DB wait events.
3. Increase the database connection pool size in the ENOVIA datasource config (e.g., `MaxPoolSize` to 100).
4. Restart the ENOVIA application service to reset the pool:
   `Restart-Service ENOVIAApp` or `systemctl restart enovia-application`.
5. Re-run the connectivity test and confirm sessions are released correctly.

## Escalation
- If timeouts persist after pool resize and restart, escalate to the Database Administration team with AWR/load data.
- Include DB server CPU, session count, and pool saturation numbers.

## Note
Do not keep raising the pool blindly; first confirm the database can handle the added connections, otherwise the DB load will simply increase.