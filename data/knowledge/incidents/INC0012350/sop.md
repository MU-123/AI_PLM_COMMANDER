# SOP - Database Connection Timeout

## Purpose
Restore reliable database connectivity for the ENOVIA application when connection timeouts occur due to pool exhaustion or database server load.

## Procedure
1. Confirm the timeout symptom and capture affected application/database error timestamps.
2. Run the DB connectivity test and assess database server load (CPU, active sessions, waits).
3. Check the current connection pool size against observed peak demand.
4. Increase the pool size in the ENOVIA datasource configuration.
5. Restart the ENOVIA application service to reset the exhausted pool.
6. Re-test connectivity and monitor pool usage over 30 minutes.

## Time Targets
- Initial connectivity check: within 10 minutes.
- Pool resize and service restart: within 45 minutes.
- Stabilization and monitoring: within 2 hours.

## Recurring Problem
If pool exhaustion repeats, the pool size is being set reactively. Perform a capacity review of concurrent ENOVIA sessions and add DB load monitoring to catch saturation before it triggers timeouts.