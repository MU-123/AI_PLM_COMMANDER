# Runbook: License Server Unavailable

## Symptom
CATIA V5 / SIMULIA clients report "Cannot obtain a license. License server is
unavailable." License checkout times out against the FLEXlm server.

## Affected Components
- License server (FLEXlm / FlexNet) on port 27000
- CATIA license client
- License pool configuration

## Steps to Resolve
1. Verify the license server process is running and the port is listening.
   `systemctl status lmgrd` / `netstat -an | findstr 27000`
2. Restart the license server services (lmgrd and vendor daemon).
3. Check the available license count in the pool (`lmstat -a`).
4. Confirm network reachability and firewall rules to the license server.
5. Check that no license checkout loops have exhausted the pool.

## Escalation
If licenses are exhausted, coordinate with the license admin to review
allocation.

## Preventions
- Alert on license server process down and pool utilisation.
- Schedule off-peak license checkouts for batch jobs.