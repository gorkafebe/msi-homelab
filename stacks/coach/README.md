# coach — a local training agent (work in progress)

**Status:** the read-only tools, the question loop with a local model, its
evaluation, the `homelab-ask` command
([runbook 19](../../docs/runbook/19-training-agent.md)), the automatic
analysis after each activity and `homelab-log`
([runbook 20](../../docs/runbook/20-activity-analysis.md)) and the weekly
plan ([runbook 21](../../docs/runbook/21-weekly-plan.md)). Design and results:
[ROADMAP_LOCAL_LLM.md](../../docs/ROADMAP_LOCAL_LLM.md).

## What is here

| Path | What |
|---|---|
| `coach/influx.py` | read-only InfluxDB 1.x client, standard library only: SELECT/SHOW only, one statement, time limit, row cap, every query logged, password in a header; loopback or Unix socket only |
| `coach/metrics.py` | pure calculations: km-effort (km + climb/100), session RPE (minutes × RPE), pace, Monday–Sunday weeks, resting-heart-rate signal |
| `coach/tools.py` | the tools the model may call, with fixed query templates and validated arguments; each result names what is **missing** |
| `coach/agent.py` | the question loop: model ↔ tools (first call compulsory, at most 6), dates computed by the code, every number of the answer checked against the tool results (one retry), saved prompt prefix |
| `coach/cli.py` | entry point inside the agent's container (no network, read-only) |
| `coach/plan.py` | the weekly plan: phases, volume progression, sessions and gym by the code; the validator; the Markdown. The week's shape comes from the private profile |
| `athlete.toml.example` | template of the private athlete profile (`~/.config/homelab/athlete.toml`, mode 600) |
| `coach/analysis.py` | the analysis of one activity: figures and tables by the code, a short comment by the model, checked |
| `host/` | the host side (system Python, standard library): the timer's pass (`pipeline.py`: state, RPE wait, fixed-text pushes, quiet hours) and `homelab-log` (`logbook.py`); the only part with a network, for the pushes |
| `host/energy.py`, `bin/homelab-coach-energy` | each job's energy from the CPU package counter (RAPL, through Prometheus) and its cost; private log and generic panel counters ([runbook 22](../../docs/runbook/22-agent-energy.md)) |
| `host/planner.py`, `bin/homelab-plan` | the plan command and the Sunday timer's job |
| `bin/homelab-coach-analyze`, `bin/homelab-log` | their commands |
| `bin/homelab-ask` | the command: lock, start the model (no network, Unix socket), run the agent, stop the model, keep the history in `~/training` |
| `agent.conf.example` | settings template for `~/.config/homelab/agent.conf` (mode 600) |
| `tests/` | unit tests, and the tools against a throwaway InfluxDB filled with **invented** data |
| `eval/` | the model evaluation: twelve invented weeks, 21 questions, `eval/run.sh` (needs the models; not run in CI) |

The tools: `list_activities`, `activity_detail`, `daily_summary`,
`weekly_load`, `run_efficiency` ("which run went worst"), `readiness`
("am I tired"), `load_model` (fitness, fatigue, form), `plan_compliance`
(planned against done), `compare_periods`, `data_coverage`. Their JSON schemas for the
model are `coach.tools.SCHEMAS`.

## Rules the code keeps (not the model)

- The model never writes a query: dates are parsed, ids must be digits, the
  metric names come from a fixed list, ranges are capped (400 days, 26 weeks,
  300 activities).
- Days and weeks are **local** (the athlete's time zone), weeks run Monday to
  Sunday.
- Heart-rate zones are the ones Garmin stores with each activity.
- Load: km-effort for running; session RPE when an RPE was logged. Other
  sports count as sessions (and sRPE), not as running; sessions the watch did
  not record come from the manual log (`homelab-log`).
- "Worst run": climb-adjusted metres per heartbeat against the median of the
  previous 8 weeks' runs of similar duration and climb per km.
- Signals (permissive thresholds): resting heart rate 7 bpm or more
  above its 4-week mean for 3 days; last 7 days' km-effort over 1.5 × the
  weekly mean of the 4 weeks before.
- The fetcher writes a second "END" point for every activity; the tools drop it.

## Tests

```sh
make coach-test
```

InfluxDB (same pinned image as the Garmin module) and the tests run with
`--network none`, talk through a Unix socket in a temporary volume, with
authentication on and random passwords made for the run. The data are in RAM
and gone at the end.
