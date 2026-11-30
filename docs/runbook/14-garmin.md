# 14 — Garmin module

**Status:** verified on the real server (2026-11-30): login, fetcher, a bulk
load of four weeks, backup and restore test. Not verified yet: the token
refresh when the access token expires ([GARMIN.md](../GARMIN.md#token-compatibility)).

The module adds InfluxDB, the garmin-grafana fetcher and a "Garmin" folder to
the same Grafana. Health data stays on the machine.

Everything — installation, the one-time manual login, two-factor codes, rate
limits, Garmin's terms of service, the official export as an alternative and
how to delete the tokens — is in [docs/GARMIN.md](../GARMIN.md).
