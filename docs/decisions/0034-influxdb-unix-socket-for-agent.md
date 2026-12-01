# 0034 — InfluxDB also on a Unix socket, so the training agent runs with no network

**Status:** in force (designed and tested on a throwaway copy, 2026-12-01; on
the server: see [runbook 19](../runbook/19-training-agent.md)).

**Context.** The local training agent ([ROADMAP_LOCAL_LLM.md](../ROADMAP_LOCAL_LLM.md),
`stacks/coach/`) reads the Garmin data and sends parts of it to a language
model. The promise is that no health data ever leaves the machine. With
`network_mode: host` ([decision 0010](0010-host-network-loopback.md)) a
container can reach InfluxDB on `127.0.0.1:8086`, but it can also reach the
internet; only the code would keep it from doing so.

**Decision.**

- InfluxDB also listens on a **Unix socket** (`INFLUXDB_HTTP_UNIX_SOCKET_ENABLED`),
  in a volume of its own, `<project>_influxdb-socket`. Same API, same
  authentication. The TCP listener on `127.0.0.1:8086` stays for Grafana and
  the fetcher.
- A one-shot service, `influxdb-socket-dir` (same pinned image, no network,
  restart "no"), gives that volume to InfluxDB's user before it starts.
- The agent's containers — the model server and the agent — run with
  **`--network none`** and talk through Unix sockets only: the agent to
  InfluxDB (volume mounted read-only, read-only account) and to the model.
  The model server has no route to anything, and no TCP port is opened, not
  even on loopback.
- The only traffic out of the machine stays the one already there (Garmin,
  ntfy). The agent's "analysis ready" push, when it exists, is sent by the
  host script with a fixed text and no health data.

**Alternatives.** A bridge network with `internal: true` (no route out, but
the agent would then need InfluxDB on that network, i.e. a second listener
anyway); keeping host networking and trusting the code (no guarantee); a
firewall rule per container (fragile with Docker and ufw, see
[runbook 08](../runbook/08-firewall-docker.md)).

**Consequences.** One more volume and a one-shot container in the Garmin
module (the container-health check ignores exited one-shot containers).
Anyone who can mount that volume can reach InfluxDB — that is, root or the
`docker` group, who can read the data volume anyway — and still needs a
password. The socket appears about half a minute after the first start of an
empty InfluxDB (it creates the accounts first), at once afterwards.
