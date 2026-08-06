# Incident Chat - Database Connection Timeout (INC0012350)

**Miguel:** ENOVIA is throwing DB connection timeouts across the plant — objects won't open. Checking `v$session` now.
**Aisha:** I see pool exhaustion on the app side, max connections reached. DB server CPU is also pinned at 95%.
**Tom:** Recommend raising the pool size in the datasource config and restarting the ENOVIA service to reset the drained pool.
**Miguel:** Done — pool bumped to 100 and ENOVIA restarted. Connectivity test passes again.
**Aisha:** Sessions are being released properly now; wait events back to normal. Monitoring for the next 30 min.
**Tom:** No more timeouts seen. Closing this out — raised DB load tracking so we catch it earlier next time.