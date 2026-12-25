# 14 — Garmin module

**Status:** verified on the real server (2026-11-30): login, fetcher, a bulk
load of four weeks, backup and restore test; the token refresh on 2026-12-02
([GARMIN.md](../GARMIN.md#token-compatibility)). The profiles, the request
guard and the new panels ([decision 0053](../decisions/0053-garmin-module-for-a-modern-watch.md))
are tested offline only.

The module adds InfluxDB, the garmin-grafana fetcher and a "Garmin" folder to
the same Grafana. Health data stays on the machine.

Everything — installation, profiles, what each watch records, requests and limits, the one-time manual login, two-factor codes, rate
limits, Garmin's terms of service, the official export as an alternative and
how to delete the tokens — is in [docs/GARMIN.md](../GARMIN.md).
