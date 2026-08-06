# INC0012351 — Teams Chat

**Fatima:** The 2am PLM sync job between engineering and manufacturing failed again. Last run shows a connection timeout.

**Jonas:** Checking the target endpoint now. Let me run a reachability test against the sync port.

**Jonas:** Target is not answering on 8443. Source side is healthy. This points to the firewall, not the data.

**Ravi:** I pulled the rule list. The PLM_SYNC_SVC rule was disabled during a recent firewall change and never re-enabled.

**Ravi:** Re-enabled the rule and the port is open again. Can you re-test connectivity?

**Jonas:** Endpoint reachable now. Restarting the failed sync job.

**Fatima:** Sync job restarted and completed cleanly. Data is flowing again — I'll flag the firewall change for review.