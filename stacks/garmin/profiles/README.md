# Fetcher profiles

A profile says **what** the fetcher asks Garmin for and **how often**. It holds
no secrets, so it is versioned. Choose one in your private `.env`:

```sh
GARMIN_PROFILE=fenix8        # or legacy-fr235, or local
```

| Profile | For | Requests per day fetched |
|---|---|---|
| [`fenix8.env`](fenix8.env) (default) | a modern high-end watch | 15, plus activities |
| [`legacy-fr235.env`](legacy-fr235.env) | an old watch without stress, HRV or readiness | 7, plus activities |
| `local.env` | your own copy of one of the above, ignored by git | the fetcher prints it at start |

The names allowed in `FETCH_SELECTION`, the number ranges and the reasons are
checked by [`guard.py`](../fetcher/guard.py) before any request: a typo makes
the container hold with a message instead of being ignored. A profile that does
not exist makes `docker compose` refuse to start.

What each measurement costs and shows: [docs/GARMIN.md](../../../docs/GARMIN.md#data-coverage).
