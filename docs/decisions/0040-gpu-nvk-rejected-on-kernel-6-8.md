# 0040 — The GPU through the open driver (NVK): fast, but rejected on kernel 6.8

**Status:** in force (2026-12-01). Phase 4 of the [roadmap](../ROADMAP.md).
[Decision 0015](0015-power-saving-no-proprietary-driver.md) stays: no
proprietary driver, GPU left as is.

**Context.** The training agent runs its model on the CPU (about 45 s a
question). The laptop's GPU (RTX 3060 Mobile, 6 GB, Ampere) is driven by
nouveau and spends 99.97 % of the time powered off (D3cold). The open
Vulkan driver, Mesa NVK, lets llama.cpp's Vulkan backend use it without the
proprietary driver. Acceptance criteria set beforehand: prompts at least 3×
faster, the GPU back in D3cold within a minute of every job, idle power not
higher.

**What was measured** (2026-12-01; Ubuntu 24.04, kernel 6.8.0, llama.cpp
`server-vulkan-b12464` pinned by digest with its own Mesa 26.0, model
Qwen3.5-4B Q4_K_M, every layer on the GPU; containers with no network and
only the GPU's render node):

| | CPU, 6 threads | NVK, without GSP | NVK with GSP (`nouveau.config=NvGspRm=1`) |
|---|---|---|---|
| prompt (pp512), tokens/s | 59.7 | 114.9 | **747.6** |
| generation (tg128), tokens/s | 11.7 | 3.6 | **42.7** |
| back in D3cold after a benchmark | — | 7-8 s | 8 s |

Without GSP nouveau cannot raise this GPU's clocks, hence the slow
generation. With GSP the short benchmarks pass every criterion.

**What failed.** Under real, repeated use the GPU got stuck awake (D3hot)
until a reboot, twice:

- the 9B model, which does not fit in 6 GB: `job timeout, channel … killed`,
  then `failed to idle channel`;
- the 4B model in the evaluation, at the second question:
  `VMM allocation failed: -22`, GSP error reports, `imem: suspend failed`,
  `can't suspend (nouveau_pmops_runtime_suspend … returned -22)`.

A GPU that cannot sleep again costs several watts until someone reboots,
and the panel's "GPU awake" alert fired as designed.

**Decision.** Do not use the GPU through NVK on this kernel; GSP off again
(the boot parameter removed). The agent stays on the CPU.

**Alternatives, for later.** A newer kernel (Ubuntu's HWE series) with a
newer nouveau, retested with the same evaluation in GPU mode
(`COACH_EVAL_GPU`, which stops at the first GPU that does not sleep); the
proprietary driver (roadmap phase 5), which reopens 0015.

**Consequences.** The evaluation runner keeps a GPU mode for such retests.
The figures above are the bar any GPU option must reach, together with a
full evaluation run in which the GPU always returns to D3cold.
