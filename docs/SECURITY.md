# Security model

What this setup protects, from whom, how — and what it does not protect.
It describes the intended configuration and how to check it; it is not a report
on any particular machine.

## Assets

| Asset | Where | Sensitivity |
|---|---|---|
| Garmin health and activity data | InfluxDB volume | **high** (personal health; activity files can include location) |
| Garmin session tokens | `garmin-tokens` volume, `garmin_tokens.json`, mode 600 | **high** (access to the Garmin account without the password) |
| Passwords (Grafana admin, InfluxDB accounts) | `.env`, mode 600, ignored by git | high |
| Training agent's settings and athlete profile | `~/.config/homelab/agent.conf`, `athlete.toml`, mode 600, never in git | high (a password; personal details) |
| Questions, answers, analyses, plans | `~/training`, mode 700, in the nightly backup | high (personal health and training) |
| Host metrics | Prometheus volume | low/medium (reveals activity patterns, versions) |
| The server itself | the laptop | high: Docker access is root access |

## Threats and what answers them

| Threat | Answer | Check |
|---|---|---|
| Someone on the LAN or the internet reaches a dashboard or database | every service listens on `127.0.0.1`; no Docker-published ports (they would bypass ufw); InfluxDB's HTTP **and** RPC ports bound to loopback | `ss -tlnp` — private ports only on `127.0.0.1` |
| Someone in the tailnet opens Grafana | Grafana keeps its login; only port 3000 is served; never `funnel` | `tailscale serve status`, `tailscale funnel status` |
| Grafana is compromised | it reads InfluxDB with a **read-only** account; it cannot change or delete health data | InfluxDB `SHOW GRANTS FOR garmin_reader` |
| Garmin password leaks | it is never stored: typed once with `getpass` in a one-shot container; refused if found in the environment | `docker compose config` shows no `GARMINCONNECT_*` |
| A login loop gets the account blocked | one login strategy, one attempt; the fetcher holds without network instead of retrying | `make garmin-test` |
| Too many requests get the account blocked | a guard counts every request (at most 1000 a day, one second apart), asks every 30 minutes, limits catch-up and history, and stops at the first 429, 427 or authentication failure until a person releases it ([0053](decisions/0053-garmin-module-for-a-modern-watch.md)) | `make garmin-test`; `cat /tmp/guard-status.json` in the container |
| Tokens leak | mode 600 in a 700 folder; not in the nightly backup, nor in `backup-volumes.sh` unless asked (`--with-tokens`); deletable ([GARMIN.md](GARMIN.md#delete-the-tokens)) | `ls -l` inside the volume |
| Backups read or changed by someone else | restic encrypts and authenticates every snapshot; repository in a 700 folder, key file mode 600 outside the repository; the monthly restore test reads every byte back ([0031](decisions/0031-nightly-restic-without-stopping.md)) | `journalctl -u homelab-restore-test` |
| Prometheus' admin API (needed for snapshots) deletes history | bound to `127.0.0.1` like every other port; only processes on this machine reach it | `ss -tlnp \| grep 9090` |
| Alert texts reveal something private | the channel (ntfy, Telegram or e-mail) is a third party: rule texts carry component names and numbers only; the optional dead man's switch receives only a ping ([0033](decisions/0033-grafana-alerting-provisioned.md)) | `grep summary stacks/monitoring/grafana/provisioning/alerting/rules.yaml` |
| The training agent sends health data out | the model server and the agent run with `--network none` and reach InfluxDB and each other only through Unix sockets; only the host scripts have a network, and they send fixed texts ([0034](decisions/0034-influxdb-unix-socket-for-agent.md), [0035](decisions/0035-activity-analysis-and-pushes.md)) — except the weekly plan's text, only if `COACH_NTFY_PLAN_CONTENT=yes` ([0037](decisions/0037-plan-text-through-ntfy-opt-in.md)) | `docker inspect -f '{{.HostConfig.NetworkMode}}'` on the agent's containers: `none` |
| The model changes or deletes data | its tools are fixed read-only queries through the read-only account; the client refuses anything but SELECT/SHOW | `make coach-test` |
| The model invents figures | the code computes the figures; every number of an answer is checked against the tool results (one retry, then a visible warning); plans are built and validated by code | `make coach-test`, the evaluation in [ROADMAP_LOCAL_LLM.md](ROADMAP_LOCAL_LLM.md) |
| Passwords leak in logs | InfluxDB's HTTP access log is off (the Python client sends credentials as query parameters); the scripts never print values | `docker compose logs influxdb` |
| Secrets or personal data published in this repository | `.gitignore`; `scripts/audit-public.sh` on every commit and on the whole history (local denylist, addresses, `*.ts.net`, MAC, e-mails, gitleaks); screenshots from invented data | [PUBLISH_CHECKLIST.md](PUBLISH_CHECKLIST.md) |
| A tampered image or package | images pinned by tag **and** digest; the fetcher built from a pinned commit with upstream's hashed lock file; the login image installs with `pip --require-hashes`; CI actions pinned to commit SHAs | `THIRD_PARTY_NOTICES.md` |
| A container escapes its limits | unprivileged users, `cap_drop: ALL`, read-only root filesystems, `no-new-privileges`, memory limits (exceptions documented: node_exporter mounts `/` read-only; the RAPL exporter is root without capabilities) | `docker inspect` |
| Dashboards load third-party content | map tiles and external images removed from the Garmin dashboard (routes are drawn without a map: a tile server would learn where you run); Grafana's update checks, news, gravatar and plugin downloads off | browser network tab |

## Known limits — not protected

- **The `docker` group equals root.** Anyone in it, or any process that can talk
  to the Docker socket, controls the machine.
- **Host networking**: containers are not isolated from each other at network
  level; the Garmin fetcher can reach every loopback service. Accepted because
  every loopback service still asks for credentials where it matters (Grafana,
  InfluxDB) and Prometheus holds no secrets.
- **No disk encryption** ([decision 0002](decisions/0002-no-disk-encryption.md)):
  physical theft exposes the data.
- **Plain HTTP inside the tailnet**: encrypted by WireGuard, but Grafana's cookie
  is not marked `Secure`.
- **Unofficial Garmin access** may breach Garmin's terms; Garmin may block it.
  The limits above are careful guesses: Garmin publishes none.
- **A modern watch says more**: sleep stages, HRV, stress and precise routes
  (home included) are in one database. Anyone with its archive, or a Grafana
  login, sees them.
- **Third-party code**: the fetcher runs upstream code with the writer account
  and access to your Garmin session; it is pinned and reviewed only partially
  (login, token handling, network use).
- **Alerts go through a third party** (ntfy, Telegram or e-mail), and the
  server's own outage is reported by an outside heartbeat service, which
  learns that the server is alive and from which address
  ([decisions 0033](decisions/0033-grafana-alerting-provisioned.md),
  [0042](decisions/0042-power-cuts-clean-poweroff-and-heartbeat.md)).
- **Text inside the data reaches the model**: an activity's name, for
  example, is typed in Garmin Connect and comes back in the tool results; a
  crafted name could steer an answer. The model can only read, has no network
  and its pushes are fixed texts, so the harm is limited to a misleading
  answer or analysis, which is checked for figures but not for advice.
- **The training agent is not a coach**: a small model and a set of rules;
  not medical advice; a person reads every plan before following it.

## Reporting

This is a personal project. If you find a problem, open an issue without
details that would help an attacker, and you will be contacted.
