# Engineer Notes: INC0012348

## Notes
- The FLEXlm daemon may be reporting healthy via lmstat while the port is still unreachable from clients.
- Firewall changes can land on the wrong security zone, leaving the client subnet blocked.
- A feature pool landing at zero available licenses behaves identically to a dead server from the user side.

## Known Fixes
- `lmgrd -c license.dat -l lmgrd.log` — bounce the license daemon to repopulate feature state.
- `lmutil lmstat -a -c @licsrv01` — list each feature and its available/used license count.
- `Test-NetConnection licsrv01 -Port 4085` — verify firewall reachability on the licensing port.