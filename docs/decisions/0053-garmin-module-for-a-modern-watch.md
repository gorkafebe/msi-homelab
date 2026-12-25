# 0053 — Adapt the Garmin module to a modern watch (fēnix 8 class)

**Status:** ready, tested offline and with invented data (2026-12-25); not
deployed and **not verified with a real fēnix 8**. Amends
[0027](0027-garmin-module-garmin-grafana.md) (what is fetched, how often) and
[0041](0041-garmin-fetcher-short-network-retries.md) (who decides to stop).

**Context.** The module was built around upstream's default selection and a
watch from 2015. A modern high-end watch adds overnight HRV, sleep stages and
score, stress, Body Battery, training readiness, training load, endurance and
hill scores, running dynamics and strength sets. Each one is another request to
a service that gives no permission and no published limits. Reading the pinned
fetcher (`2e9ecadb`) showed that it has no protection of its own:

- after a 429 it waits 30 minutes and asks again, without end;
- after weeks without a sync it asks for the whole gap at once;
- it ignores a mistyped measurement name;
- it asked every 5 minutes whether there was something new, although the watch
  only uploads when it syncs with the phone.

**Decision.**

1. **Profiles in git**, without secrets, chosen by `GARMIN_PROFILE`: `fenix8`
   (default) and `legacy-fr235`. A measurement is on only if the watch records
   it, the fetcher stores it **and** the dashboard shows it.
2. **A guard around the unmodified upstream file**
   ([`guard.py`](../../stacks/garmin/fetcher/guard.py)): settings checked before
   any request; every request counted, at least one second apart, at most 1000
   per UTC day; the first 429 or 427 and any authentication failure stop it,
   with a marker that says "not before" 48 hours later; at most 7 days of
   automatic catch-up; manual history in blocks of at most 14 days.
3. **Ask every 30 minutes**, not every 5.
4. **The dashboard** shows the new data, folds what needs an accessory, says how
   old each group of data is, filters by watch, and draws the route without a map.
5. **Library versions stay**: garminconnect 0.3.20 for the login, 0.3.7 for the
   fetcher.

**Alternatives.**

| Alternative | Why not |
|---|---|
| Keep the old selection | the new watch's most useful data would be missing |
| Turn everything on | 25 requests per day fetched and more per piece of gear, for data without a panel, typed by hand or from accessories |
| Patch the upstream fetcher | every update would mean redoing the patch; the guard touches two methods of the library and one function of the script, and stops if they change |
| Only tell the user to be careful | the dangerous moments (a 429, a long gap) happen with nobody watching |
| Move the login to garminconnect 0.3.23 | its improvements (outages no longer reported as wrong credentials, no repeated password submission) matter for a login, and there are already valid tokens. Worth doing **before** the next login, if one is ever needed |
| Move the fetcher to a newer garmin-grafana (garminconnect 0.3.21) | better error handling, but a login that retries by itself after a 429, and a token refresh in real use to verify again. Only if Garmin changes something that breaks 0.3.7 |

**Consequences.** With `fenix8`, 48 requests a day without new data and about
180–280 on a normal day (upstream's settings: 288 without new data). Data shows
up to half an hour later. After a long absence the older days must be loaded by
hand. A stop needs a person: that is the point. The guard depends on the
structure of the pinned file; a new upstream commit needs its tests to pass
first (`make garmin-test` runs the real file and library against a stand-in).
A new image tag (`2e9ecadb-g1`) leaves the previous image in place for going
back. Weight disappears from the default selection.
