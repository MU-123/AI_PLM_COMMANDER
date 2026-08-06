# CATIA Check-in Failed - Teams Transcript

- **Rahul:** The check-in is stalling and the console shows a timeout while hitting the ENOVIA data source.
- **Priya:** That matches the pattern from the last deployment. The connector pool goes stale overnight.
- **Aman:** Before you bounce it, confirm the connector service is even running and note the PID for the logs.
- **Rahul:** Service is up but idle connections look dead. I am going to restart it now.
- **Priya:** Good. After restart, also clear the connector local cache or the old descriptors get reused.
- **Aman:** Verify the database link to the ENOVIA data source once the service comes back, then retry the check-in.
- **Rahul:** Model checked in cleanly. Cache cleared and the DB port responds on the first attempt.