# INC0012351 — Engineer Notes

## Notes
- The failure always surfaces as a connection timeout, not a data error, because the job dies before any records transfer.
- The target endpoint was never down; the port was closed by a firewall rule change that slipped through change-control.
- Check the change-management log when reachability fails despite a healthy source.

## Known Fixes
1. Re-enable the sync service firewall rule:
   `netsh advfirewall firewall set rule name=PLM_SYNC_SVC new enable=yes`
   Re-opens the sync port blocked by the firewall change.

2. Restart the failed sync job after connectivity is restored:
   `syncctl restart --job plm_eng_to_mfg`
   Re-queues the job once the endpoint is reachable.

3. Verify end-to-end reachability on the sync port:
   `test-netconnection manu-sync.plm.corp -port 8443`
   Confirms the firewall change is actually resolved before restarting.