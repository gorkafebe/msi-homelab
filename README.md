# msi-homelab

A gaming laptop turned into a headless home server: **how it was set up**, **how
it is monitored** (Prometheus + Grafana, everything on loopback, reachable only
through Tailscale), an optional **Garmin module** that puts your watch data
in the same Grafana, and an optional **local training agent** — a small
language model on the CPU that answers questions about that data, analyses
each activity and writes a weekly plan — without the data ever leaving the
machine.

![Garmin dashboard, intraday view (invented demo data)](docs/images/garmin-intraday.png)

| Training and recovery (invented demo data) | Garmin, one year (invented demo data) |
|---|---|
| ![Readiness, load, status, HRV and a route without a map](docs/images/garmin-training.png) | ![Garmin long-term](docs/images/garmin-long-term.png) |

Server health (real machine, overview):

![Server overview](docs/images/server-overview.png)

The server was set up to host Sound Archive, a personal audio project with a
map, which is paused until the storage grows. This repository documents the
server, the panel and the Garmin module, which work on their own.

## Try it in three commands

Needs Docker with Compose v2 and free ports 13300, 18086 and 18088.

```sh
git clone <this repository's URL> msi-homelab && cd msi-homelab
scripts/init-env.sh                                  # .env with random passwords, never printed
make demo COMPOSE_PROJECT_NAME=homelab-dev           # then open http://127.0.0.1:13300
```

A year of **invented** Garmin-like data and both dashboards, read-only, in RAM.
It imitates a modern high-end watch; what your panels show depends on your
model ([data coverage](docs/GARMIN.md#data-coverage)), and `DEMO_PROFILE=fr235`
imitates an old one.
`make demo-down COMPOSE_PROJECT_NAME=homelab-dev` removes it.

## How it fits together

```mermaid
flowchart LR
  ex["node_exporter + RAPL + textfile collectors"] --> prom["Prometheus"]
  prom --> graf["Grafana :3000<br/>Server (MSI) · Garmin"]
  gc(("Garmin Connect")) -. "session tokens only" .-> fetch["garmin-grafana fetcher<br/>+ request guard"]
  fetch --> influx["InfluxDB"]
  influx -- "read-only account" --> graf
  graf -- "tailscale serve (tailnet only)" --> you["your devices"]
  influx -- "Unix socket, read-only account" --> coach["training agent + local model<br/>(no network)"]
  coach -- "SSH: homelab-ask, ~/training" --> you
```

Everything listens on `127.0.0.1`; images, upstream code, packages and CI
actions are pinned; the Garmin password is never stored and the fetcher stops
instead of retrying a login, and at the first sign of a rate limit; the training agent and its model run with no
network at all. Why: [docs/decisions/](docs/decisions/).

## Repository map

| Path | What |
|---|---|
| [stacks/monitoring/](stacks/monitoring/) | node_exporter, RAPL exporter, textfile collector, Prometheus, Grafana; optional `pvpc` and `apphealth` profiles |
| [stacks/garmin/](stacks/garmin/) | InfluxDB, fetcher built from a pinned commit with a request guard, profiles per kind of watch, one-shot login, derived dashboard, demo, offline tests |
| [stacks/coach/](stacks/coach/) | the local training agent: read-only tools, question loop with llama.cpp, activity analysis, weekly plan, evaluation, offline tests ([runbooks 19–21](docs/runbook/19-training-agent.md)) |
| [docs/runbook/](docs/runbook/) | installing and configuring the server, step by step |
| [docs/](docs/) | [ARCHITECTURE](docs/ARCHITECTURE.md) · [SECURITY](docs/SECURITY.md) · [GARMIN](docs/GARMIN.md) · [lessons](docs/lessons.md) · [ROADMAP_LOCAL_LLM](docs/ROADMAP_LOCAL_LLM.md) · [ROADMAP](docs/ROADMAP.md) · [PUBLISH_CHECKLIST](docs/PUBLISH_CHECKLIST.md) |
| [host/](host/) · [scripts/](scripts/) · `Makefile` | host templates · env, audit, backup, dashboard and screenshot scripts · `make help` |

## Terms of service and limits

The Garmin module uses **unofficial** access
([garmin-grafana](https://github.com/arpanghosh8453/garmin-grafana),
[python-garminconnect](https://github.com/cyberjunky/python-garminconnect)); it
**may breach Garmin's terms of service** and can be blocked at any time. The
official data export is the safe alternative ([GARMIN.md](docs/GARMIN.md)). Not
medical advice — neither the dashboards nor the training agent, whose answers
and plans come from a small local model and a set of rules
([ROADMAP_LOCAL_LLM.md](docs/ROADMAP_LOCAL_LLM.md)).

**Not verified:** the Garmin module's profile for a modern watch (fēnix 8 class) with a real one:
only offline tests and invented data so far. Also the training agent's analysis of a real activity and its Sunday plan timer
(questions on real data, a plan made by hand and the 15-minute timer are). No off-site backups yet. Alerts go
to a phone through ntfy, and an outside heartbeat says when the server itself is down; in a
power cut it powers off cleanly and boots by itself when the power returns
([runbooks 18](docs/runbook/18-alerts.md), [23](docs/runbook/23-power-cuts.md)).

## History and credits

History starts here (November 2026); earlier work was private and is summarised
in the runbook and decisions. Garmin dashboard and fetcher by Arpan Ghosh
(garmin-grafana, BSD-3-Clause). Language model runtime: llama.cpp (MIT);
models downloaded by hand ([THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)). Battery driver:
[BeardOverflow/msi-ec](https://github.com/BeardOverflow/msi-ec). Own code: MIT.
