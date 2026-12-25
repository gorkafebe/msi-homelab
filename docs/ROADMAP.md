# Roadmap

**Written 2026-12-01.** Where the project stands and where it goes next. Each
phase has a goal, the reason, the work, and how we know it is done. Every
design change still gets its decision page and runbook, and only what was
checked is marked verified. Nothing personal goes into this repository: the
training agent's profile and outputs stay in private files.

Priorities for the coming months, in order: **the training agent** (better
use of the data, a plan that adapts) and **energy and the GPU** (measure the
agent's cost, then decide on the GPU with numbers). Reliability work that is
not urgent waits, with its risk written down.

## Where the project stands

**Solid:** everything on loopback and no published ports; images, upstream
code, packages and actions pinned; offline tests in CI; a public-repository
audit; decisions and runbooks with honest statuses; nightly backups with a
monthly restore test; alerts on a phone; the Garmin module with a login that
never loops; a training agent whose model and agent have no network, whose
figures are computed by code, and which was evaluated on invented data
([ROADMAP_LOCAL_LLM.md](ROADMAP_LOCAL_LLM.md)).

**Gaps, by area:**

| Area | Gap | Risk |
|---|---|---|
| Backups | every copy on the server's own SSD | **high** — one disk failure loses the history; accepted for now, revisited within weeks |
| Garmin | the profiles, the request guard and the new panels are tested offline only, not with a modern watch ([0053](decisions/0053-garmin-module-for-a-modern-watch.md)) | medium |
| Alerts | no dead man's switch: an outage is silent | medium |
| Training load | the load signal is a 7-day / 28-day ratio (an acute:chronic workload ratio), a measure the research has largely discredited ([below](#why-not-the-acutechronic-ratio)) | medium — a misleading signal |
| Heart-rate zones | from an estimated maximum, not a test | medium — zones may be off |
| Plan | adapts to the volume done, not to how sessions went (compliance, RPE, freshness) | medium |
| Evaluation | 21 questions written by the tools' author, on invented data | medium |
| Data from the watch | free text from the data (activity names) reaches the model as is | low (read-only, no network) |
| Energy and heat | the agent's energy per job is not recorded; the CPU peaks at 97-100 °C during inference | low |
| GPU | unused; CPU-only inference takes 15-120 s per question | low — it works, slowly |

## Phase 1 — Training-load model and robustness

**Goal:** replace the weakest part of the agent's reasoning with the standard
model, and close small robustness gaps. **Touches production:** no (a branch,
merged by hand).

- **Fitness, fatigue and form** (CTL, ATL, TSB): exponentially weighted
  averages of daily load (42 and 7 days), form = yesterday's fitness minus
  yesterday's fatigue — the Banister-derived model used by training
  software, preferred in the literature to the acute:chronic ratio. Computed
  for both loads the agent has: km-effort (external) and session RPE
  (internal). Shown in `readiness`, in the activity analysis and in the plan.
  The current ratio signal stays until the owner decides to switch (phase 2).
- **Plan compliance:** each week, planned against done, session by session
  (run on the planned day ±1, km done / planned); a tool for questions
  ("how did last week go?") and the second criterion of "which session went
  worst" chosen at the start.
- **Data hygiene:** free text from the data (activity names) cut, stripped of
  control characters and marked as data in the prompts.
- **Stale data:** how many days since the watch last synced, in `readiness`
  and the plan (no new push).

**Done when:** offline tests with values worked out by hand; the evaluation
still passes; decision page; runbook updates.

### Why not the acute:chronic ratio

The ratio of the last week's load to the last four weeks' was promoted to
predict injuries, then criticised as a statistical artefact with no
predictive gain over the acute load alone (Impellizzeri et al., *Sports Med*
2020; Lolli et al., *Br J Sports Med* 2019); meta-analyses since call for
caution. Exponentially weighted fitness, fatigue and form keep the useful
idea — compare recent with habitual load, with decay — without the ratio's
artefacts, and are what endurance software uses (TrainingPeaks' Performance
Manager, Golden Cheetah).

## Phase 2 — Calibration and a plan that adapts

**Goal:** zones and plans that fit the person, not an average.

- **A field test** in the plan at the end of each block (for example 30 min
  all-out on a steady climb, average heart rate of the last 20 min ≈
  lactate-threshold heart rate), logged with `homelab-log umbral <bpm>`,
  which updates the private profile; zones from the threshold (5 zones as %
  of LTHR) replace the estimate.
- **Adaptation:** next week's volume and intensity from compliance, RPE and
  form, with bands written in the profile (e.g. form well below zero for
  several days → lighter week); the owner decides whether this replaces the
  ratio signal.
- **A block report** at the end of each phase: fitness trend, volume,
  efficiency trend on comparable runs, resting heart rate.

**Done when:** a season simulated under several invented histories stays
valid; the test session and the zone update tested; decision page.

## Phase 3 — The agent's energy and heat, measured

**Status:** built and first figures taken (2026-12-01,
[decision 0039](decisions/0039-agent-energy-accounting.md)): about 0.35 Wh
and 45 s per question with 6 threads, 0.41 Wh and 51 s with 4, same heat;
6 threads kept. A month of real jobs still to collect.

**Goal:** know what each answer, analysis and plan costs, before deciding on
the GPU.

- Energy per job from the CPU package counters (RAPL, already in
  Prometheus): read before and after each job, stored in the private log;
  monthly Wh and cost with the electricity-price metric the panel already
  has.
- A generic metric of agent runs and energy (no health data) for the panel.
- Heat: compare 4 and 6 threads on time, energy and peak temperature; pick by
  numbers.

**Done when:** a month of real jobs with energy and time; the thread choice
recorded.

## Phase 4 — The GPU without the proprietary driver

**Status:** done, **rejected on kernel 6.8** (2026-12-01,
[decision 0040](decisions/0040-gpu-nvk-rejected-on-kernel-6-8.md)): with GSP
the 4B model reads prompts 12.5× and writes 3.6× faster than the CPU, but under
repeated use the GPU twice failed to suspend and stayed awake until a reboot.
To retest on a newer kernel; otherwise phase 5.

**Goal:** see how far the GPU goes on the open driver already in use.

The open Vulkan driver (Mesa NVK, conformant on this generation) lets
llama.cpp's Vulkan backend use the GPU with no change of kernel driver.
Published results put it at roughly half the proprietary stack or less for
inference, still well above the CPU. Plan: install the Mesa Vulkan driver
(one package, reversible), run the pinned Vulkan build of llama.cpp with the
GPU passed to the container, measure speed, energy per job, and — most
important here — that the GPU goes back to D3cold after each job, as it
does today 99.97 % of the time.

**Done when:** measured; a decision page saying keep CPU, use NVK, or try the
proprietary driver. Accept NVK if prompts are at least 3× faster, the GPU is
back in D3cold within a minute of a job, and energy per job is not higher.

## Phase 5 — The proprietary driver (only if phase 4 falls short)

**Status:** not pursued for now (owner's choice, 2026-12-01): the agent stays
on the CPU, which already answers within a minute; the electricity cost is
negligible ([decision 0039](decisions/0039-agent-energy-accounting.md)), so a
GPU would only buy speed. Next step instead: retest the open driver on a
newer kernel in a few months, with the evaluation's GPU mode.

**Goal:** the fastest local inference, if it is worth its cost.

Reopens [decision 0015](decisions/0015-power-saving-no-proprietary-driver.md):
signed DKMS modules with the existing Machine Owner Key, runtime D3 (on by
default for laptops of this generation, but several reports show GPUs that
never reach D3cold — to be measured, with the panel's "GPU awake" alert as a
guard), a written rollback, then speed and a bigger model re-evaluated.

**Done when:** idle power before/after measured over a week; rollback tested;
decision page.

## Phase 6 — Evaluation as a regression test

**Goal:** know that a change did not make the answers worse.

- A **private** question set from real questions (the answer history), with
  answers checked against the tools; never in git. The public set stays
  invented.
- `make coach-eval` (local, needs the model): runs both sets, keeps a score
  history; run before merging changes to prompts, tools or models.
- New models re-evaluated every few months on the same sets; the runtime
  image updated on the same cadence, pinned by digest.

## Phase 7 — A newer watch

**Goal:** use what a newer Garmin records, without code changes for each field.

**Done, offline (2026-12-25):** the module fetches and shows what a modern watch
records, with a limit on requests ([0053](decisions/0053-garmin-module-for-a-modern-watch.md)).
**Next:** deploy it, check it with the first real data, and only then the agent
([design](ROADMAP_LOCAL_LLM.md#with-a-modern-watch-design-only-2026-12-25)).
 The tools detect what exists (`data_coverage`),
the readiness facts add HRV against its own baseline (e.g. 7-day mean against
60-day normal range), and climbing activity types are confirmed with real
data.

## Phase 8 — Reliability (when the owner decides)

- **Backups off the SSD:** an external disk and an encrypted off-site copy
  with restic (`restic copy`), restore test extended to both.
- **Dead man's switch** (runbook 18, step 4).
- A restore drill of the agent's private files.

## Phase 9 — The public repository

- A demo of the agent on invented data (`make coach-demo`), CPU-only.
- Release notes per milestone; the profile template and runbooks reviewed
  for a reader who is not the owner.

## Order and rough timing

Phases 1-3 first (weeks), 4 next, 5 only if needed, 6 continuously from
phase 2, 7 when the watch changes, 8 as soon as the owner chooses the
backup media.
