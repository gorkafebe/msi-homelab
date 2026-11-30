# 0033 — Alerts with Grafana alerting, provisioned from git; one channel chosen in .env

**Status:** in force (2026-11-30); rules verified in a throwaway Grafana, not
yet enabled on the panel; channel: to choose. Supersedes the "designed, not
enabled" half of [0017](0017-grafana-login-alerts-design-only.md).

**Context.** Decision 0017 left alerts as a design: no channel and no
thresholds had been chosen. Since then there are backups to watch, the Garmin
fetcher can hold, and the reboot tests showed what normal looks like.

**Decision.**

- **Grafana alerting**, not Prometheus rules plus Alertmanager: nothing new to
  run, and one machine with one person does not need Alertmanager's grouping
  and silences.
- Rules **provisioned from a file in git** (`rules.yaml`), like the dashboards:
  reviewable, versioned, not editable in the UI. Thresholds from the original
  design, checked against two weeks of data; CPU throttle events dropped
  (normal here, see runbook 18).
- One **channel**, chosen by pointing `ALERT_CONTACT_FILE` at a file (ntfy,
  Telegram or e-mail), with its secrets in `.env`. Default: none — the rules
  run and show in Grafana, nobody is notified.
- **Container health** exported by a one-minute host timer (`docker inspect`,
  read-only), because Prometheus cannot see Docker health; it also reveals a
  holding Garmin fetcher.
- An **optional dead man's switch** ping from the same timer, for the one case
  the server cannot report: being down.

**Alternatives.** Alertmanager (one more service); cAdvisor for container
metrics (heavier, and it reports resource use, not health checks); a
self-hosted ntfy (it could not warn when the server is down, and the phone
would need Tailscale always on).

**Consequences.** If Grafana is down, no alerts — the "target down" rule covers
Prometheus, not Grafana itself; the dead man's switch covers the whole
machine. Every channel is a third party that reads the alert texts, which is
why they carry only component names and numbers.
