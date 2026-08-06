# Teams: INC0012347

**Sofia:** Anyone else seeing big CATPart uploads to 3DSpace die partway through?

**Kenji:** Yes, the temp partition hosting the file store is pegged at 100%. Old fragments never got cleaned up.

**Lucia:** I purged files older than two days and restarted the upload worker service.

**Kenji:** Why did it tank even with the worker alive? It should be splitting the stream.

**Sofia:** The worker can't buffer a stalled transfer once spill disk is full — it just aborts.

**Lucia:** Cache cleared and a fresh transfer finished. Verification on my side is clean.

**Kenji:** Great, uploading is stable again. Closing this ticket.