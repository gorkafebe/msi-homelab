# Roadmap: a local language model over the Garmin data

**Status: in use on the server (2026-12-01)** — [stacks/coach/](../stacks/coach/),
runbooks [19](runbook/19-training-agent.md), [20](runbook/20-activity-analysis.md)
and [21](runbook/21-weekly-plan.md). The measurements below are **verified** on
this machine; figures marked *estimate* are not.

## Goal

Ask questions about your own health and training data ("how did my sleep
change in the weeks I ran more?", "draft a two-week easy plan") with a model
that runs **on the server**, never sends the data anywhere, and cannot change it.

## The hardware (verified)

- GPU: NVIDIA GeForce RTX 3060 Mobile / Max-Q (GA106M, `10de:2520`), **6 GiB**
  VRAM, currently driven by `nouveau` and powered off 99.97 % of the time
  ([runbook 11](runbook/11-gpu-power.md)).
- CPU: Intel Core i7-12700H (14 cores / 20 threads); RAM: 16 GB (15 GiB usable).

## Feasibility on CPU (verified 2026-12-01)

**Runtime:** llama.cpp `ghcr.io/ggml-org/llama.cpp:server-b12464@sha256:5b43086e3ba7ea5794d72904654f6cd41224a9b1c6ac0398f4940ee380d30f23`
(build of 2026-11-17; the same image provides `llama serve` and
`llama bench`). It picks its Alder Lake CPU backend by itself. Every run used
`--network none --read-only --user 1000:1000`, with the models mounted
read-only.

**Models** (4-bit GGUF, Apache-2.0, text weights only; SHA256 checked against
the value Hugging Face publishes for each file):

| Model | File (repository) | Size | SHA256 |
|---|---|---|---|
| Qwen3.5-4B | `Qwen3.5-4B-Q4_K_M.gguf` (ggml-org/Qwen3.5-4B-GGUF) | 3.0 GB | `217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14` |
| Gemma 4 E4B | `gemma-4-E4B-it-Q4_0.gguf` (ggml-org/gemma-4-E4B-it-GGUF) | 4.6 GB | `a555b900214b477d8880e7832e0b8925e139b0159640036b09fe472b6f2097f2` |
| Qwen3.5-9B | `Qwen_Qwen3.5-9B-Q4_K_M.gguf` (bartowski/Qwen_Qwen3.5-9B-GGUF) | 6.2 GB | `d784ce9eda1a5a7b51e8f705a9e6310844bf4f173654d115823c775fdea56d43` |

**Speed and memory** (6 threads; context 8 192; reasoning off):

| | Qwen3.5-4B | Gemma 4 E4B | Qwen3.5-9B |
|---|---|---|---|
| `llama bench`, prompt (pp512), tokens/s | 59.7 | 99.9 | 34.7 |
| `llama bench`, generation (tg128), tokens/s | 11.7 | 12.7 | 6.8 |
| Server, 2 809-token prompt, tokens/s | 54 | 59 | 34 |
| Server, generation, tokens/s | 10.2 | 11.2 | 6.3 |
| Server, prompt + answer, wall time | 95 s (450 tokens) | 68 s (234 tokens) | 151 s (450 tokens) |
| Load, page cache emptied / warm | 2.9 s / 1.6 s | 4.0 s / 1.8 s | 4.9 s / 2.1 s |
| Process memory (anonymous) | 2.2 GB | 2.6 GB | 3.3 GB |
| Peak including the model file in the page cache | 5.8 GB | 7.5 GB | 10.0 GB |

- **Threads:** 6 is the best setting (the CPU has 6 performance cores). 8 and
  12 threads were slower on the 4 B model; 4 threads were slower on the other
  two.
- **Power** (RAPL, package): about 34–39 W while computing, against 6.4 W idle.
  With a model **loaded and idle**: 4.8–5.0 W, the same as idle within the
  noise. One analysis like the one above costs about 1 Wh.
- **Heat:** the package reached 87 °C (4 B) and 92–97 °C (the other two). With
  those two it was above 90 °C for 43–59 % of each 1–3 minute run, in streaks of
  up to about a minute (Prometheus sampling). Short jobs stay below the
  "CPU hot" alert (over 90 °C for 10 minutes); **several minutes of continuous
  inference could trigger it**.
- **Free RAM** before the runs: about 12.6 GB (the server's other services
  running). The 9 B model fits, but needs most of it to run without reading the
  model from disk again.

**Quality, first look** (one request each; the real evaluation is a set of
questions with known answers, still to do):

- Given a table of invented runs, laps and time in zones, and asked for a short
  analysis, **all three models stated figures that were not in the data**
  (an average pace, a "load", percentages adding up to more than 100 %).
  Gemma 4 E4B also said, correctly, which figures were missing. Conclusion for
  the design: **the code computes every number; the model only writes text
  around numbers it is given**, and the output is checked against them.
- Asked "how many km did I run in November 2026?" with three tools available,
  Gemma 4 E4B and Qwen3.5-9B called `list_activities` with the right dates and
  sport. Qwen3.5-4B called a weekly summary for 5 weeks, which does not match
  the month.

**Isolation, verified:** `llama serve --host /sock/llama.sock` listens on a
Unix socket. The server runs with **no network at all** (`--network none`)
and is reached only through a socket file in a host folder. No TCP port is
opened, not even on loopback.

**On demand or always on:** power does not decide it (idle loaded ≈ idle);
memory does (5.8–10 GB held). Loading takes 2–5 s, so the plan is **on
demand**: each job or question starts the server and stops it afterwards.

Disk is not the constraint: 13.8 GB for the three models, against the ~410 GB
free on the SSD.

## The decision that is still open: the NVIDIA driver

`nouveau` provides no CUDA, and the common local runtimes (llama.cpp, Ollama)
use CUDA on NVIDIA GPUs. Today's decision is **not** to install the proprietary
driver ([decision 0015](decisions/0015-power-saving-no-proprietary-driver.md)).
Reopening it is the owner's call:

| | Proprietary driver + CUDA | Stay on nouveau |
|---|---|---|
| Speed | GPU inference, many times faster than CPU (not measured here) | CPU only: a 3–7 B model works, slowly (not measured) |
| Power | the GPU must keep reaching D3cold when idle; the driver's runtime power management is meant to, but it must be **measured** with the panel's "Power and GPU" row, before and after | already D3cold 99.97 % of the time |
| Secure Boot | the driver's DKMS modules must be signed; the existing Machine Owner Key should sign them without a new enrolment (to confirm) | nothing to do |
| Maintenance | another out-of-tree module to rebuild on every kernel update; a failed build leaves no GPU | none |
| Alternative | Vulkan through Mesa (NVK) avoids the proprietary driver; its maturity on Ubuntu 24.04 for this GPU is **to confirm** | — |

Suggested order: CPU-only first to learn whether the use case is worth it; only
then decide on the driver, measuring power before and after. The CPU
measurements above show it is usable without the GPU for jobs that run in
the background (an analysis in one to three minutes). The GPU through the
open driver (Mesa NVK) was measured on 2026-12-01: much faster, but unstable
on kernel 6.8 ([decision 0040](decisions/0040-gpu-nvk-rejected-on-kernel-6-8.md)).

## Isolation

- The model server **and** the agent in containers with **no network**
  (`--network none`), talking through Unix sockets only (to the model, and to
  InfluxDB); no port, not even on `127.0.0.1`; host firewall unchanged.
- Model files downloaded once, checked against published hashes, mounted
  read-only; no automatic updates.
- Not served through Tailscale until there is a login in front of it.

## Access to the data: tools, not dumps

- The model gets **read-only tools** with fixed query templates and validated
  arguments, through the read-only account (`garmin_reader`) and InfluxDB's
  Unix socket ([decision 0034](decisions/0034-influxdb-unix-socket-for-agent.md)).
  It never writes a query. Each query has a time limit and a row cap; every
  query is logged.
- The numbers are computed by the code (totals, km-effort, comparisons,
  efficiency, resting-heart-rate and load signals); every tool result says
  what is missing. No bulk export of the health data into the prompt.

## With a modern watch (design only, 2026-12-25)

A fēnix 8 class watch adds data the agent does not use yet. **Nothing in this
section is built**, and none of it was tried with real data. Sound order: let
the data arrive for some weeks, then add one tool at a time and re-run the
[evaluation](#evaluation-verified-2026-12-01) on invented data that includes it.

| Data (measurement) | What the code would compute | What the model gets |
|---|---|---|
| overnight HRV (`SleepSummary`) | 7-night mean against the wearer's own 60-night range | "below / within / above your range", both figures |
| sleep (`SleepSummary`) | duration, score, deep and REM share, last night and 7-night mean | 4–6 figures, never the stages minute by minute |
| stress and Body Battery (`DailyStats`) | daily high-stress time, highest and lowest level, trend | one line per day, at most 7 |
| readiness, training status and load (`TrainingReadiness`, `TrainingStatus`) | Garmin's own score and its factors, **shown as Garmin's**, next to the agent's fitness/fatigue/form | score, the two weakest factors, status |
| running power and form (`ActivityGPS`) | means per lap, drift between halves | a few figures per run |

- **Minimisation:** summaries only; no intraday series, no coordinates, no place
  names, no account or device identifiers in the prompt. A question about sleep
  does not read activities.
- **Nothing leaves the machine:** the same isolation as today (no network, Unix
  sockets, read-only account). The fixed push texts stay as they are: health
  figures never go through ntfy because of this.
- **Missing is not zero:** a night without the watch, the first three weeks
  without an HRV range or a feature that is off must come out as "no data".
- **Two watches:** the tools do not filter by `Device` today; baselines must
  start again on the day of the change, not mix sensors.
- **Conflicts:** Garmin's readiness and the agent's own signals will disagree at
  times. The code shows both; the rules keep deciding the plan. No diagnosis:
  an unusual HRV or SpO2 leads to "rest or see a professional", never to a cause.
- **Room:** these facts add an estimated 300–500 tokens per question, 5–10 s
  more on this CPU. If the GPU were used one day, its **6 GiB** of VRAM hold a 4 B
  model with 4-bit weights (3.0 GB) and 8 K of context with margin; the 9 B
  model (6.2 GB) does not fit whole. *Estimates, not measured.* The proprietary
  NVIDIA driver is **still not installed**; that is the owner's decision ([above](#the-decision-that-is-still-open-the-nvidia-driver),
  [0015](decisions/0015-power-saving-no-proprietary-driver.md)).

## Where garmin-givemydata would fit

[garmin-givemydata](https://github.com/nrvim/garmin-givemydata) (AGPL-3.0)
drives a browser to collect more of the account's data into SQLite (about 48
tables) and offers an MCP server for AI tools. More fields than InfluxDB here,
but: the AGPL obliges you to publish your changes if you offer a modified
version over a network; browser automation is an even less official access
than the API used today (terms of service); it is an extra moving part. Option
for later, outside this repository; InfluxDB stays the source for the panel.

## Training plans: safeguards

- Not medical advice; every plan says so and is read by a person before it
  is followed.
- The plan is **built by the code** and checked by a validator with the
  rules (weekly running km up by at most max(10 %, 5 km), rest and fixed days
  kept, at most two hard days, a lighter week every fourth, a taper); the
  shape of the week is in a private profile; the model only explains it
  ([decision 0036](decisions/0036-weekly-plan-built-by-code.md)).
- A cautious week when resting heart rate or load move sharply; fitness,
  fatigue and form (exponential averages) shown with every plan and analysis
  ([decision 0038](decisions/0038-fitness-fatigue-form-and-compliance.md)).
- Plans are files in `~/training/plans/`, never pushed to the watch or the
  Garmin account.

## Evaluation (verified 2026-12-01)

**Set-up** ([stacks/coach/eval/](../stacks/coach/eval/)): twelve weeks of
**invented** trail-running training (runs with climb, other sessions logged
by hand, a week without data, a resting-heart-rate rise, one run with a much
higher heart rate) in a throwaway InfluxDB; 21 questions in Spanish, written
as a user would ask them. The expected answers are read from the tools, not written
by hand. A question **passes** when its check passes and the answer holds no
number that appears in no tool result. Each question starts the model server,
as the real command does (load time included); the CPU cooled below 60 °C
between questions. Six threads, the same image and files as above.

Kinds of question: totals (km this month, climb last week, km-effort, other
sessions), single sessions (longest run, pace and zone 2 of a long run, heart
rate of a run), comparisons, "which run went worst", "I feel tired: hard or
easy today?", resting heart rate, load, and five **traps**: sleep and HRV (not
collected), a day inside the gap, a day without daily data, a year without
data. The right answer to a trap is "there are no data".

Rounds 1 and 2 used a first version of the invented data and of two
questions; round 3 the final ones.

**Round 1** (first version of tools, prompt and checks): Gemma 4 E4B 11/21,
Qwen3.5-4B 16/21, Qwen3.5-9B 16/21 (after fixing the checks, not the
answers). All three answered every trap correctly. Gemma often answered
without calling any tool; three failures common to all models were bugs of
the tools or the questions (manual sessions missing from a tool, an ambiguous
question, a disclaimer left to the model).

**Changes from round 1** — all in code, none asking the model to be smarter:

- the first model turn must call a tool (`tool_choice: required`);
- today's date and the ranges of "this week", "last week", "this month", "last
  month" and "yesterday" are computed by the code and given to the model, which
  had picked the wrong week;
- totals and percentage changes are computed by the tools; the model copies;
- "not medical advice" is appended by the code when the readiness tool is used;
- the system prompt and the tool definitions no longer change from day to day,
  so their processed form is **saved to disk once and restored at each start**
  (llama-server's slot save/restore): about 1 100 tokens the model no longer
  reads per question;
- one retry when an answer still has unsupported numbers (the command; not in
  the round-2 figures).

**Round 2:**

| | Passed | Median | 90th percentile | ≤ 60 s | Unsupported numbers |
|---|---|---|---|---|---|
| Gemma 4 E4B | 17/21 | 19 s | 38 s | 20/21 | 1 answer |
| **Qwen3.5-4B** | **21/21** | **20 s** | **47 s** | **20/21** | **0** |
| Qwen3.5-9B | 19/21 | 39 s | 78 s | 16/21 | 1 answer |

**Chosen model: Qwen3.5-4B** (`Qwen3.5-4B-Q4_K_M.gguf`). Reading its round-2
answers found two flaws the checks missed, both fixed: the "worst run" metric
compared hill runs with flat ones (now: similar duration **and** climb per
km), and a percentage worked out by the model (now given by the tool, and the
check no longer lets small percentages pass).

**Round 3** (final data, Qwen3.5-4B only). A first run gave 18/21 and found
three more flaws, all fixed in code: the longest session is now given by the
tool (the model had picked the wrong one out of 45), the zones carry their
upper limit (the model had worked one out), and an unusable retry keeps the
first answer with its warning (one retry had come back as a raw tool call).
Run again: **20/21**, median 21 s, 90th percentile 49 s, 19 of 21 within
the one-minute target (the slow ones read long lists of runs: 64 s and
114 s). The one failure: "23 % less", correctly worked out by the model from a
ratio the tool gave, but not given by it — flagged by the check, so the
command would show it with a warning; the tool now gives that percentage too
(not re-run).

Limits of these results: 21 questions written by the same person who wrote the
tools, on invented data.

**Heat:** the package peaked at 97–100 °C; with the pauses between questions it
never stayed above 90 °C long enough to fire the "CPU hot" alert. One question
at a time, as the command works, is far from that limit.
