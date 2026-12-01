# 21 — The weekly plan: `homelab-plan`

**Status:** installed on the server (2026-12-01): the command, a first plan
made by hand, the Sunday timer enabled, and `homelab-plan generar` on a saved
plan sending the "plan listo" push and the plan's text (both received on the
phone). **Not seen yet:** a plan made by the timer. Verified on invented data (2026-12-01): a
first plan made end to end in about a minute (model and agent with no
network), and every week from the first one to the race valid under the rules
with four different histories (unit tests). Design:
[decision 0036](../decisions/0036-weekly-plan-built-by-code.md).

## Goal

Every Sunday at 20:00, the plan for the next Monday–Sunday in
`~/training/plans/`, read over SSH with `homelab-plan`, and a push "Plan de la
semana listo". Not medical advice; never sent to the watch.

## Requirements

- `homelab-ask` working ([page 19](19-training-agent.md)) and, for the pushes,
  the agent's ntfy topic ([page 20](20-activity-analysis.md)).
- Your profile, `~/.config/homelab/athlete.toml`, mode 600 (from
  [`stacks/coach/athlete.toml.example`](../../stacks/coach/athlete.toml.example)).
  Never commit it.

## Steps

1. The command:

   ```sh
   ln -sf <repo>/stacks/coach/bin/homelab-plan ~/.local/bin/homelab-plan
   ```

2. A first plan now, for next week, to read it before the first Sunday:

   ```sh
   homelab-plan generar && homelab-plan
   ```

3. The Sunday timer:

   ```sh
   sudo sh -c 'for f in homelab-coach-plan.service homelab-coach-plan.timer; do
     sed "s#<user>#<your user>#; s#<repo>#<absolute path of this repository>#" <repo>/host/systemd/$f > /etc/systemd/system/$f; done'
   sudo systemctl daemon-reload && sudo systemctl enable --now homelab-coach-plan.timer
   systemctl list-timers 'homelab-coach-*'
   ```

4. Optional — **the plan's text on the phone** as well, right after the push
   ([decision 0037](../decisions/0037-plan-text-through-ntfy-opt-in.md)): it
   sends the week's sessions to the ntfy server, a third party.

   ```sh
   echo "COACH_NTFY_PLAN_CONTENT=yes" >> ~/.config/homelab/agent.conf
   homelab-plan generar          # the plan is kept; the push and the text are sent again
   ```

## Everyday use

```sh
homelab-plan                       # the latest plan
homelab-plan generar               # next week's plan; if it is already made, only the push (and text) again
homelab-plan rehacer               # make it again on purpose (e.g. after changing the profile)
homelab-plan normal                # after a cautious week, if you feel fine: the normal week
homelab-plan generar 2027-01-11    # the plan of a given week (a Monday)
homelab-log carrera 12 70 6 +400   # while the watch does not sync: log runs, or the plan cannot see them
```

Change the race date in `athlete.toml` when it is official; the next plan uses it.

## Verify

- After the first Sunday: `journalctl -u homelab-coach-plan.service -n 20 --no-pager`
  ends without errors; the push arrives at 20:00; `homelab-plan` shows the new week.
- The plan's top lines say where it starts from (your data, or the previous
  plan when there are none) and why a week is cautious.

## Undo

```sh
sudo systemctl disable --now homelab-coach-plan.timer
sudo rm /etc/systemd/system/homelab-coach-plan.{service,timer}
rm ~/.local/bin/homelab-plan
```

The plans stay in `~/training/plans/`.
