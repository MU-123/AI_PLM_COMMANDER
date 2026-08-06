# SOP: CATIA License Acquisition Failure

## Purpose
Recover CATIA V5 license acquisition when the FLEXlm server is down or the license pool is exhausted.

## Procedure
1. Confirm the FLEXlm service process is actually running and restart it if stopped.
2. Check the available license count in the pool for the required feature.
3. Verify network reachability to the license server on port 4085.
4. If a firewall is blocking the port, request a rule update and re-test connectivity.
5. Ask the user to relaunch CATIA V5 and confirm the license is checked out.

## Time Targets
- Acknowledge: 10 minutes
- Server/pool diagnosis: 25 minutes
- Resolution: 45 minutes

## Recurring Problem
Occurs when the daemon crashes overnight or when concurrent designers exhaust the fixed feature count. Adding redundant servers reduces impact.