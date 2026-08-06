# Engineer's Notes - INC0012350

## Notes
- Timeouts traced to connection pool exhaustion combined with high database server load.
- App-side sessions stayed allocated, starving new requests of a DB connection.
- Server load should be validated before pool growth, otherwise more connections worsen contention.
- After service restart, monitor pool re-warmup before assuming the fix is fully validated.

## Known Fixes

1. `sqlplus -L system/pass@dbhost:1521/ENOVIA` - Verify DB reachable and check `v$sysstat` load before resizing the pool.
2. Increase `MaxPoolSize` to 100 in the ENOVIA datasource configuration to relieve exhaustion.
3. `Restart-Service ENOVIAApp` - Reset the exhausted connection pool and release stale sessions.