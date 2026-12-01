# 0035 — Automatic analysis of each activity; fixed-text pushes on a topic of their own

**Status:** in force (verified on invented data 2026-12-01; on the server: see
[runbook 20](../runbook/20-activity-analysis.md)).

**Context.** The training agent ([decision 0034](0034-influxdb-unix-socket-for-agent.md),
[runbook 19](../runbook/19-training-agent.md)) answers questions on demand.
It should also analyse every activity without being asked, and say on the
phone when the analysis is ready — while no health data leaves the machine.

**Decision.**

- A **systemd timer every 15 minutes** runs one pass: list the watch's
  activities of the last 14 days (agent container, no network), compare with
  `~/training/state.json`, and act. The first pass only records what is
  there; an activity first seen more than 7 days after its date (a bulk load
  of history) is recorded and skipped. `homelab-coach-analyze <id>` analyses
  any activity by hand.
- Every activity of the watch is analysed (runs in full; other sports
  shorter). The analysis **waits for the RPE** logged with `homelab-log`, at
  most 12 hours; logging an RPE starts it at once.
- The **code computes every figure** and writes the tables; the model writes
  a comment of at most five sentences from those figures, checked like an
  answer (one retry, then a visible warning). Output: Markdown in
  `~/training/analyses/`, mode 600, read over SSH; never sent to the watch or
  to Garmin.
- **Pushes**, sent by the host script — the only part with a network — with
  **fixed texts** and no figure: "Nueva actividad: apunta el RPE …" when a
  new activity is seen without an RPE, "Análisis listo …" when one is
  written. On an ntfy **topic of their own**, not the alerts' one, so either
  can be muted alone. None from 23:00 to 07:00: they wait until morning.
- The same lock as `homelab-ask`: one model at a time.

**Alternatives.** The analysis in the push (convenient, but the text — health
data — would go to a third party); one push a day at a fixed time (leaks
less timing, rejected: the push should come when the analysis is ready); the alerts' topic (no separate mute).

**Consequences.** ntfy (a third party) learns roughly **when** an activity
happened, from the push times, and nothing else: the accepted cost of
instant pushes.
Anyone who knows the topic can read those fixed texts: it is long and
random. The model runs about half a minute per activity, at background
priority.
