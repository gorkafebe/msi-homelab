# 0047 — A second backup repository, copied from the first

**Status:** the mechanism is ready and tested (2026-12-21); **where the copy goes is
not decided**, so nothing leaves the disk yet
([runbook page 26](../runbook/26-second-backup.md)).

**Context.** Every copy is on the server's only drive ([0031](0031-nightly-restic-without-stopping.md)):
losing it loses the data and the backups together.

**Decision.** Half an hour after the nightly backup, `restic copy` sends its
snapshots to a second repository, and a monthly test restores from that one
alone. The nightly backup does not change and does not depend on the network. The
second repository has the same password, so the key in the password store opens
both, and the same chunker parameters, so copies deduplicate. A local path (an
external disk) is refused when no repository is there: an unplugged disk is an
alert, not a folder quietly filled on the same drive.

**Alternatives.** Moving the only repository off-site (a network fault would stop
the nightly backup, and restores would be slower); a second `restic backup` (reads
the services twice, and the two copies differ); `rsync` of the repository (copies
its damage too).

**Consequences.** Whoever holds the second copy sees encrypted blocks, their size
and the times. **A key that can delete lets an intruder on this server delete both
copies:** prefer a provider key without delete rights, or object lock, and then
set `OFFSITE_KEEP=""`. Until USB is trusted ([0045](0045-usb-controller-without-runtime-suspend.md))
an external disk should not be the only second copy.
