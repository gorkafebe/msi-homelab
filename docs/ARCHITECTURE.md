# Architecture

One laptop running Ubuntu Server; two Docker Compose files; one Grafana; an
optional training agent started on demand.

```mermaid
flowchart LR
  subgraph host["Laptop (Ubuntu Server) — everything listens on 127.0.0.1"]
    direction LR
    subgraph mon["stacks/monitoring/compose.yaml"]
      ne["node-exporter :9100"]
      rapl["node-exporter-rapl :9101<br/>(root, no capabilities, /sys only)"]
      tg["textfile-gen<br/>(tmpfs .prom files)"]
      pf["price-fetch<br/>(profile pvpc)"]
      bb["blackbox-exporter :9115<br/>(profile apphealth)"]
      prom["Prometheus :9090<br/>30 days / 10 GB"]
      graf["Grafana :3000<br/>folders: Server (MSI), Garmin"]
    end
    subgraph gar["stacks/garmin/compose.garmin.yaml (optional)"]
      influx["InfluxDB 1.11 :8086 (RPC :8088)<br/>auth on"]
      fetch["garmin-fetch<br/>(holds without tokens)"]
      login["garmin-login<br/>(one-shot, by hand)"]
    end
  end
  tg --> ne
  pf --> ne
  ne --> prom
  rapl --> prom
  bb --> prom
  prom -->|PromQL| graf
  fetch -->|writer account| influx
  influx -->|InfluxQL, reader account| graf
  login -->|garmin_tokens.json| fetch
  garmin(("Garmin Connect")) -.->|tokens only| fetch
  login -.->|one manual login| garmin
  ts["tailscaled (serve, tailnet only)"] -->|HTTP| graf
  you["Your laptop or phone<br/>(Tailscale)"] -.->|WireGuard| ts
  subgraph coach["stacks/coach (optional, on demand, --network none)"]
    agent["agent<br/>(read-only tools)"]
    llm["llama-server<br/>(local model)"]
  end
  influx -->|Unix socket, reader account| agent
  agent <-->|Unix socket| llm
  agent -->|files| tr["~/training<br/>(answers, analyses, plans)"]
  hostjob["host scripts and timers"] -.->|fixed-text pushes| ntfy(("ntfy"))
```

## Data flows

| From → to | What | How often |
|---|---|---|
| kernel (`/proc`, `/sys`) → node-exporter → Prometheus | host metrics | every 15 s |
| `/sys/class/powercap` → node-exporter-rapl → Prometheus | CPU energy counters | every 15 s |
| textfile-gen → tmpfs → node-exporter | GPU power state, fans, charge limits, throttling, updates | every 15 s |
| public price API → price-fetch → tmpfs (optional) | electricity price | every 15 min |
| blackbox-exporter → a local web app (optional) | GET health URLs | every 30 s |
| Garmin Connect → garmin-fetch → InfluxDB | health data, activities | asks every 30 min, only with valid tokens; at most 1000 requests a day |
| Prometheus, InfluxDB → Grafana | queries when a chart is drawn | on demand |
| InfluxDB (Unix socket) → training agent ↔ local model | fixed read-only queries; the model sees only what the tools return | per question; one pass every 15 min (new activities); Sunday evening (plan) |
| host scripts → Prometheus (loopback) and the textfile folder | each agent job's energy: two counter samples, the idle power, the price; generic counters per kind (`coach.prom`) | per job |
| health timer → textfile folder | containers, how the last boot ended, watchdog, USB, failed units, disk health | every minute (disk: read hourly) |
| health timer → an outside heartbeat service (optional) | a ping a minute while Prometheus and Grafana answer, no data: the service alerts when pings stop | every minute |
| host scripts → ntfy (optional) | fixed texts ("análisis listo", "plan listo"); the plan's text only if opted in ([0037](decisions/0037-plan-text-through-ntfy-opt-in.md)) | per activity or plan |

## Ports (all bound to 127.0.0.1)

| Port | Service | Login |
|---|---|---|
| 3000 | Grafana (also served inside the tailnet) | yes |
| 9090 | Prometheus (admin API on, for backup snapshots) | **no** — loopback only |
| 9100, 9101 | node_exporter, RAPL exporter | no — loopback only |
| 9115 | blackbox_exporter (optional) | no — loopback only |
| 8086, 8088 | InfluxDB HTTP, backup RPC (Garmin module) | yes (HTTP) |
| 13300, 18086, 18088 | demo Grafana and InfluxDB (`make demo`, throwaway) | demo: read-only anonymous |

## Volumes

| Volume | Content | Persistent |
|---|---|---|
| `<project>_prometheus-data` | metric history | yes |
| `<project>_grafana-data` | Grafana's database | yes |
| `<project>_textfile-gen` | `.prom` files | tmpfs, 1 MB, rebuilt at start |
| `<project>_influxdb-data` | Garmin time series | yes |
| `<project>_garmin-tokens` | session tokens, hold marker, count of today's requests | yes |
| `<project>_influxdb-socket` | InfluxDB's Unix socket, for the training agent | no data in it |

The volume **keys** match the original deployment, so the same project name
adopts its history ([decision 0024](decisions/0024-adopt-existing-volumes.md)).

## Why it is built this way

- Host networking and loopback binding, because Docker-published ports bypass
  the firewall ([0010](decisions/0010-host-network-loopback.md)).
- Configuration as files: datasources and dashboards are provisioned from git;
  the UI cannot save over them.
- The Garmin module is a second compose file that **adds** to the first; the
  Grafana provisioning files are mounted one by one so it can add its own
  ([0026](decisions/0026-single-grafana-two-folders.md)).
- The upstream Garmin dashboard is vendored unchanged and transformed by a
  deterministic script that CI re-runs ([0029](decisions/0029-heatmap-without-plugin.md)).
- The training agent opens no port: the model and the agent run with no network
  and talk through Unix sockets ([0034](decisions/0034-influxdb-unix-socket-for-agent.md));
  the code computes every figure and the model only writes text around them
  ([0036](decisions/0036-weekly-plan-built-by-code.md)).

## Resource use

Measured on the original deployment (2026-11-02/03, idle): Grafana ~210–250 MiB,
Prometheus ~40–60 MiB, node_exporter ~10 MiB; Prometheus grows ~15.5 MB/day.
Measured in the demo (2026-11-26): InfluxDB ~240–280 MiB with a year of invented
data (28 MB on disk); Grafana up to 820 MiB drawing three years of
the Garmin dashboard at once ([GARMIN.md](GARMIN.md#size-memory-and-retention)). Training agent (2026-12-01): the
model takes about 3 GB of process memory plus its file in the page cache while
it runs (it is stopped after each job), 34–39 W of CPU package power while
computing and nothing when idle ([ROADMAP_LOCAL_LLM.md](ROADMAP_LOCAL_LLM.md)).
