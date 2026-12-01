# 0038 — Fitness, fatigue and form; plan compliance; text from the data is data

**Status:** in force (branch `fase-1`, 2026-12-01; offline tests, and the
evaluation: 19/21, then 21/21 after one prompt rule — no figures of its own
in advice — and one check fixed, the two questions run again). Phase 1 of
the [roadmap](../ROADMAP.md).

**Context.** The agent's only load signal compared the last 7 days with the
4 weeks before (an acute:chronic workload ratio). The research has largely
discredited that ratio as an injury predictor (Impellizzeri et al., *Sports
Med* 2020; Lolli et al., *Br J Sports Med* 2019). The plan could not say how
a week went against what was planned. Free text typed in Garmin Connect
(activity names) reached the model as is.

**Decision.**

- **Fitness, fatigue and form** (`metrics.fitness_fatigue`, tool
  `load_model`): exponentially weighted averages of daily load with 42 and 7
  days, form = yesterday's fitness − yesterday's fatigue; started at the mean
  of the first 28 days to soften the start-up bias; for km-effort and session
  RPE. Shown in `readiness`, the analysis and the plan. When the watch has
  sent nothing for 7 days or more, the result says it is **not reliable**
  (days without data would otherwise count as rest).
- The existing ratio signal is **kept** until the owner chooses form-based
  bands instead (roadmap phase 2); both are shown.
- **Plan compliance** (tool `plan_compliance`): each planned run matched with
  a run on the same day, the day before or after; done (≥ 70 % of the km),
  partial or missed; extra runs listed. Used for "how did the week go" and as
  the second criterion of "which session went worst".
- **Text from the data** is cleaned (control characters removed, 60
  characters at most) and the prompt says it is data, never instructions.

**Alternatives.** TRIMP from heart rate as the load (needs reliable zones:
roadmap phase 2); a fitted Banister model with individual time constants
(needs performance tests to fit — not enough data).

**Consequences.** Two more tools for the model (a longer, cached prompt
prefix). Form is relative, not a prediction: it is shown with its method.
