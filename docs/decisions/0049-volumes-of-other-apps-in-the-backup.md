# 0049 — Files of other apps in the nightly backup, straight from their Docker volumes

**Status:** in force (2026-12-21); rehearsed with a real app into a throwaway
repository: backup, restore test and a byte-by-byte comparison.

**Context.** The nightly backup could dump another app's database
(`PG_DUMP_CONTAINERS`) and copy the user's own folders (`EXTRA_DIRS`), but not
files an app keeps in a Docker volume, such as uploads: they belong to the app's
own user. A database without its files is half a backup.

**Decision.** `EXTRA_VOLUMES` in `backup.conf` lists volumes to copy.

- **Read-only, without stopping the app, and after the databases:** a file
  uploaded in between is an extra file in the backup, never a row whose file is
  missing.
- The copy is handed to the backup's user so that restic runs without
  privileges; the original owner and mode of each file go in `<volume>.owners`.
- A volume that does not exist is an error: `docker run` would create it empty
  and back up nothing, every night, successfully.
- The restore test needs the volume not empty and as many files as were copied.

**Alternatives.** Running restic as root with the volumes mounted (more
privilege, every night); stopping the app (downtime); a volume plugin.

**Consequences.** The files are staged once more on the same disk during the
backup: with many gigabytes of uploads, this needs another look. A file
deleted between the dump and the copy leaves a row without its file.
