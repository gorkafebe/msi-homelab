# 0036 — The weekly plan is built and checked by the code; the model only explains it

**Status:** in force (verified on invented data 2026-12-01; on the server: see
[runbook 21](../runbook/21-weekly-plan.md)).

**Context.** A plan every Sunday evening for the next Monday–Sunday, toward
a goal race, around fixed days — all of it set in a private profile.
The evaluation of the local models ([ROADMAP_LOCAL_LLM.md](../ROADMAP_LOCAL_LLM.md))
showed that a 4 B model copies figures well and computes them badly; a plan
is mostly figures (km, climb, minutes, intervals, sets).

**Decision.**

- **The code builds the plan** (`stacks/coach/coach/plan.py`): the phase from
  the weeks left to the race (base, build, specific, taper), the week's
  running km from what was really done the week before (or from the previous
  plan when there are no data, which the plan says), its split by day, the
  climb, the sessions from a small library that progresses inside each phase,
  and the gym exercises by phase.
- **The shape of the week is private**: which day is rest, which are the
  two quality runs, the easy runs, the long run and another fixed sport, and
  where the gym goes, are listed in the profile; the repository only holds a
  neutral default.
- **A validator in code** checks every plan before it is written, whatever
  the shape: rest days empty, the other sport's days kept and never hard, at
  most two hard days and never consecutive nor the day before the long run,
  gym only on a quality day, weekly running km up by at most
  max(10 %, 5 km), a lighter week every fourth, a taper, the long run at most
  +15 min on the previous one and 40 % of the running time. A plan that
  breaks a rule is not written. Tests run the whole season under several
  invented shapes and histories.
- **The model** writes an introduction and one or two sentences per session,
  as JSON constrained by a schema; any text with a figure that is not in the
  plan is dropped.
- **Signals** (resting heart rate, load jump; permissive thresholds)
  give a cautious week with a warning; `homelab-plan normal` makes the normal
  one on request.
- The athlete profile (race, heart rate, current volume, week shape) is a private file,
  `~/.config/homelab/athlete.toml`, mode 600, mounted read-only into the
  agent's container; never in git. TOML, because Python reads it without a
  dependency. Heart-rate zones come from the profile's maximum, computed from
  each activity's samples, not from the watch's zones.
- The plan is a Markdown file in `~/training/plans/`, announced with a
  fixed-text push; never sent to the watch or to Garmin. Not medical advice.

**Alternatives.** The model writes the plan as JSON and the validator
corrects it (planned at first: more freedom, but most of the work would be
undoing the model's arithmetic); a published training plan copied by hand (no
use of the data).

**Consequences.** The plan is as good as the rules and the session library,
which are code anyone can read and change; it adapts to what was done, not to
how it felt beyond the RPE and the signals. Without data from the watch it
progresses from the previous plan, so logging runs by hand
(`homelab-log carrera`) matters while the watch does not sync.
