# Engineer Notes: INC0012347

## Notes
- Large CATPart transfers stream to a temp spill area before final placement in 3DSpace.
- Once the spill partition saturates, transfers stall at an arbitrary percentage instead of failing upfront.
- Purging stale fragments plus a service restart resolves the most cases without data loss.

## Known Fixes
- `find /dsp/data/upload_tmp -type f -mtime +2 -delete` — deletes leftover transfer fragments older than two days.
- `systemctl restart dsuploadworker` — resets upload worker state and drops held stream handles.
- `rm -rf /dsp/cache/*` — wipes the upload cache so the retry starts with a clean slate.