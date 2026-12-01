# 0037 — The weekly plan's text through ntfy, only on request

**Status:** in force (2026-12-01). An exception, chosen on purpose, to "no
health data leaves the machine" ([0034](0034-influxdb-unix-socket-for-agent.md),
[0035](0035-activity-analysis-and-pushes.md)).

**Context.** The weekly plan is read over SSH; the push only says it is ready.
Reading the week's sessions on the phone, without opening a terminal, is
convenient enough that it may be worth sending them.

**Decision.**

- A setting in the private `agent.conf`, **`COACH_NTFY_PLAN_CONTENT=yes`**,
  makes `homelab-plan` send, right after the fixed "plan listo" push, a second
  message with the plan as plain text: the week, the phase, the volume, one
  line per session (time, km, climb, zone, steps) and the gym exercises.
- **Off by default**: without the setting nothing but the fixed texts is sent.
- The text leaves out the goal race's name and date; it is built by the code
  from the saved plan (`coach.plan.phone_text`), never by the model, and cut
  under 4 KB (ntfy.sh turns longer messages into attachments).
- The same topic as the agent's other pushes.

**Alternatives.** A self-hosted ntfy server reachable only through Tailscale
(the plan would not leave the private network; one more service to run —
left for later); a shorter summary without steps or zones (less useful).

**Consequences.** With the setting on, **the plan's text goes to the ntfy
server** (ntfy.sh, a third party), which keeps messages for some hours, and
anyone who knows the topic can read it. The topic must stay long, random and
private; turn the setting off to stop it.
