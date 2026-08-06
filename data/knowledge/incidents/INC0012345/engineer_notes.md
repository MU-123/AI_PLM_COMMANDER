# CATIA Check-in Failed - Engineer Notes

## Investigation Notes
- 09:14 the designer reported the check-in operation hanging with a connection timeout while accessing ENOVIA.
- 09:16 the enovia-connector service status was checked; the process was listed as running but idle sockets were stale.
- 09:19 the connector event log showed repeated open-drain failures against the ENOVIA data source port.
- 09:22 a restart of the service immediately restored responsiveness; the cache clear then stopped descriptor re-use.
- 09:28 the database connectivity probe to the ENOVIA data source returned a successful TCP exchange.
- 09:31 the designer confirmed the CATIA model was visible in the 3DEXPERIENCE vault after retry.

## Known Fixes
- `Restart-Service -Name "EnoviaConnector"` — breaks the stale pool and re-establishes fresh connections.
- `Remove-Item "$env:ProgramData\Enovia\Connector\cache\*" -Force -Recurse` — purges stale cached descriptors that get reused on retry.
- `Test-NetConnection -ComputerName "enovia-datasource" -Port 1521` — confirms the database link before declaring the connector healthy.