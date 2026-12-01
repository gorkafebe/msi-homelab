# 22 — The training agent's energy and cost

**Status:** planned on the server (branch `fase-3`). Verified on the server's
own Prometheus (2026-12-01): a 30 s test load measured as 21 W average
package power and 500 J above idle; the dashboard's new queries accepted;
16 evaluation questions measured (about 0.35 Wh a question with 6 threads,
0.41 Wh with 4 — keep `COACH_THREADS=6`).
Design: [decision 0039](../decisions/0039-agent-energy-accounting.md).

## Goal

Know what each answer, analysis and plan costs in energy and money, and keep
the figures to decide about the GPU ([roadmap](../ROADMAP.md), phases 4-5).

## Requirements

- The training agent ([pages 19-21](19-training-agent.md)) and Prometheus on
  `127.0.0.1:9090` with the RAPL exporter ([page 13](13-monitoring.md)).
- For the cost: the `pvpc` profile of the monitoring stack (electricity price).

## Steps

Nothing to install beyond updating the repository: the agent's commands
measure themselves. For the report command:

```sh
ln -sf <repo>/stacks/coach/bin/homelab-coach-energy ~/.local/bin/homelab-coach-energy
```

## Use

```sh
homelab-coach-energy              # this month: jobs, minutes, Wh, Wh per job, euros, by kind
homelab-coach-energy 2027-01      # another month
tail -3 ~/training/logs/energy.jsonl
```

In Grafana, server dashboard, row **Training agent**: jobs in 24 h, energy
and cost in 30 days, energy and time per job, last job, energy per day by kind.

## Verify

- After a question: a new line in `~/training/logs/energy.jsonl` with
  `added_j`; `grep homelab_coach_ <repo>/stacks/monitoring/textfile/coach.prom`.
- The row fills in Grafana within a minute (node_exporter reads the file).

## Undo

The measurement is part of the commands; to drop the counters, delete
`stacks/monitoring/textfile/coach.prom` (the row then shows no data).
