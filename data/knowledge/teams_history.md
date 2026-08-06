# Teams history - PLM Support channel (extracted)

**Marie.Curie:** Anyone seen check-in timeouts to ENOVIA today? Getting
"Connection timeout while accessing ENOVIA" on CATIA check-in.

**Sam.L2:** Had that a few times. Restarting the enovia-connector fixes it
and clears the stale connection pool. Check INC0009876 for the steps.

**Lead:** If check-in timeouts recur >3x a week, raise a problem record with
PLM Infra.

**Alex.Infra:** Also watch for ENOVIA login lockouts — reset the password,
unlock the account, verify SSO mapping.

**Priya.L2:** Database connection timeouts are usually connection-pool
exhaustion; raise the pool size and restart the ENOVIA app service.

**Lead:** For license issues, restart lmgrd and check the pool with lmstat.