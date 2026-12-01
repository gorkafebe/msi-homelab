# 0039 — The training agent's energy, measured per job from RAPL

**Status:** in force (branch `fase-3`, 2026-12-01). Phase 3 of the
[roadmap](../ROADMAP.md).

**Context.** The agent runs a language model on the CPU for each question,
activity analysis and weekly plan. Before deciding anything about the GPU
(roadmap phases 4-5) the CPU's cost per job must be known, measured rather
than estimated ([decision 0021](0021-power-total-is-a-model.md)).

**Decision.**

- Each job (`ask`, `analysis`, `plan`) is measured by the host script that
  runs it, from the CPU **package** energy counter (RAPL) that Prometheus
  already scrapes every 15 s ([decision 0019](0019-rapl-capless-root-exporter.md)):
  the counter's samples just before the start and the end give the average
  package power over the job; the idle power (the lowest 1-minute power in
  the 6 hours before — a 10-minute window failed with jobs one after another:
  it never held a quiet minute) is subtracted; the difference times the job's real
  duration is the **energy the model added**. No waiting: the answer is not
  delayed.
- Cost: that energy at the electricity price of the moment, when the panel
  has the price (profile `pvpc`).
- Recorded twice: one line per job in `~/training/logs/energy.jsonl`
  (private: it shows when jobs ran) and **generic counters per kind** in the
  panel's textfile folder (`coach.prom`: jobs, seconds, joules, euros — no
  health data), shown in a "Training agent" row of the server dashboard.
  `homelab-coach-energy` prints a month.
- Measuring never fails a job: without Prometheus the job runs and its
  figures stay empty.

**Alternatives.** Reading `energy_uj` directly (root only on this kernel);
waiting for the next scrape after each job (exact window, but delays every
answer by up to 15 s); a wall-power meter (the real total, but hardware to
buy — RAPL leaves out the screen-less rest of the laptop).

**First figures** (2026-12-01, 8 evaluation questions each, Qwen3.5-4B):
6 threads 44.8 s and 0.35 Wh per question, 4 threads 50.7 s and 0.41 Wh;
package power about 33 W either way (the CPU runs at its power limit), peak
95-97 °C either way. **6 threads stay**: faster, less energy, same heat. At
0.35 Wh a question costs well under a hundredth of a cent: the GPU decision
is about speed and idle behaviour, not the electricity bill.

**Consequences.** Package energy only (the CPU, not the whole laptop — see
0021); a shift of up to one scrape interval at each end of the window, small
against jobs of 20-120 s; jobs shorter than one interval may get no figure.
The textfile counters reveal in Prometheus when the agent ran — local data,
kept 30 days.
