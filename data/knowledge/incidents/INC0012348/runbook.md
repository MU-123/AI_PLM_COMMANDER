# Runbook: License Server Unavailable

## Symptom
CATIA V5 cannot obtain a license from the FLEXlm license server. Users see a "license unavailable" prompt at startup or when launching a module.

## Affected Components
- FLEXlm license manager (lmgrd) on the license host
- Network path to the license server on port 4085
- CATIA V5 client license cache

## Steps to Resolve
1. `lmutil lmstat -a -c @licsrv01` — confirm the server answers and check feature counts.
2. `netstat -ano | findstr 4085` — verify port 4085 is listening and not filtered.
3. `Test-NetConnection licsrv01 -Port 4085` — confirm reachability and rule out a firewall block.
4. `lmutil lmdiag -c @licsrv01` — show which features have zero available licenses.
5. Restart the FLEXlm daemon via `lmgrd -c license.dat -l lmgrd.log` if the server process is down.

## Escalation
Route to the Licensing Admin if the pool is genuinely exhausted so the feature can be expanded.

## Senior escalation state
If port 4085 stays unreachable after the firewall change, escalate to Network/Security teams to validate the new rule is deployed to the correct zone.