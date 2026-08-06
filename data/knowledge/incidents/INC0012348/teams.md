# Teams: INC0012348

**Neha:** License server isn't responding from the CATIA V5 clients on this floor.

**Arjun:** Checked `lmstat` — the daemon is up but the network path is dead. Looks like a firewall block on 4085.

**Suresh:** I updated the firewall rule to allow inbound 4085 to the license host.

**Arjun:** Bad, we still can't reach it. Can you confirm the allowed list has the right subnet?

**Suresh:** Right, I applied it to the wrong zone. Pushing the corrected rule now.

**Neha:** Reachable now and CATIA checks out a license cleanly.

**Suresh:** Resolved. Monitor if it flips again overnight.