# 0041 — The Garmin fetcher retries network failures, briefly; everything else still holds

**Status:** in force; deployed on the server 2026-12-02 (offline tests pass;
a real network failure going through the retries is not seen yet). Amends the "never start again" rule of
[decision 0028](0028-garmin-login-tokens-only.md) for network failures only.

**Context.** On 2026-12-01 the fetcher started 3 s after a reboot, before
the server could resolve names. The library could not reach Garmin with its
tokens, took that for an expired session, fell back to asking for a password
(no terminal: end of file) and exited; the wrapper, which treats any exit
the same, wrote its marker and held. Nothing was fetched until a person
released it, although there had been no login attempt at all — there was no
network to make one.

**Decision.**

- Before the first run, the wrapper waits up to **3 minutes** for Garmin's
  API name to resolve.
- A run that ends on a **network** error (name resolution, unreachable,
  refused, timeout — recognised in the fetcher's last 200 lines of output,
  kept in memory by a small runner) is retried after **30, 60 and 120 s**.
  A run that had lasted 10 minutes gets the three retries again.
- When the wait or the retries run out: a **"network" hold without a
  marker** — unhealthy container, the usual alert; a restart once the network
  works resumes by itself.
- **Anything else still holds with a marker**, as before: expired or refused
  session (401/403), rate limit (429: a retry would lengthen a block), any
  other error.
- The window is short on purpose: the server's network is normally stable;
  a failure that lasts minutes means something is wrong, and is better
  reported than hidden by retries.

**Alternatives.** Make Docker wait for the network (`network-online` is
reached before name resolution works here); long, exponential retries (they
would hide real network problems for hours); classify by exit code (the
upstream code exits 1 for everything).

**Consequences.** One small Python runner in the image (the fetcher's output
still goes to the container log unchanged). The classification depends on
the text of the errors: an unrecognised network error holds with a marker —
the safe side. Tested offline (`make garmin-test`, cases 2-3 and 9-13).
