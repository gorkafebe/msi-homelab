# 20 — Automatic analysis after each activity, and `homelab-log`

**Status:** installed on the server (2026-12-01): the agent's own ntfy topic
(a test push with the pipeline's code arrived on the phone), the commands,
the first pass by hand (recorded, nothing analysed), the timer enabled and
its first pass (exit 0, about 1 s with nothing new). **Not seen yet on the
server:** a real activity going through (the watch has not synced). Verified on invented data (2026-12-01):
the first pass records without analysing, a new activity waits for its RPE,
`homelab-log rpe` starts the analysis at once and the Markdown file is
written (mode 600) in about 20–30 s; the quiet hours and the merging of
pushes by unit tests. Design: [decision 0035](../decisions/0035-activity-analysis-and-pushes.md).

## Goal

After every activity the watch records: a reminder on the phone to log how
hard it felt (RPE 1–10), then an analysis written in `~/training/analyses/`
and a "ready" push. The pushes carry fixed texts, never data.

## Requirements

- `homelab-ask` working ([page 19](19-training-agent.md)): same model,
  settings and InfluxDB socket.
- The ntfy app on the phone.

## Steps

1. **A topic of its own** for the agent's pushes (not the alerts' one):

   ```sh
   pass generate -n training/ntfy-topic 32
   ```

   Subscribe to it in the ntfy app (server `ntfy.sh`, that topic), then add
   to `~/.config/homelab/agent.conf`:

   ```sh
   echo "COACH_NTFY_URL=https://ntfy.sh/$(pass show training/ntfy-topic)" >> ~/.config/homelab/agent.conf
   ```

2. **The commands** on your `PATH`:

   ```sh
   ln -sf <repo>/stacks/coach/bin/homelab-log ~/.local/bin/homelab-log
   ln -sf <repo>/stacks/coach/bin/homelab-coach-analyze ~/.local/bin/homelab-coach-analyze
   ```

3. **A first pass by hand**: it only records the activities already there.

   ```sh
   homelab-coach-analyze && homelab-log ver
   ```

4. **The timer**, like the backup ones:

   ```sh
   sudo sh -c 'for f in homelab-coach-analyze.service homelab-coach-analyze.timer; do
     sed "s#<user>#<your user>#; s#<repo>#<absolute path of this repository>#" <repo>/host/systemd/$f > /etc/systemd/system/$f; done'
   sudo systemctl daemon-reload && sudo systemctl enable --now homelab-coach-analyze.timer
   systemctl list-timers 'homelab-*'
   ```

## Everyday use

```sh
homelab-log rpe 7                  # RPE of the latest activity waiting for one
homelab-log rpe 7 <id>             # of a given activity
homelab-log fuerza 45 5            # another session today: minutes, RPE
homelab-log bici 90 6 ayer         # (fuerza/gimnasio, escalada, bici, natación, otro; día = hoy, ayer, AAAA-MM-DD)
homelab-log carrera 12 70 6 +400   # a run the watch did not record: km, minutes, RPE, [día], [+climb]
homelab-log ver                    # last entries, activities waiting for an RPE
ls -t ~/training/analyses | head   # the analyses, newest first
```

Without an RPE the analysis is written anyway 12 hours after the activity
was first seen.

## Verify

- A test push, with the same code and settings as the timer (fixed text):

  ```sh
  python3 -I -c '
  import sys; sys.path.insert(0, "<repo>/stacks/coach/host")
  import common as C, pipeline as P
  c = C.read_conf()
  P.post(c["COACH_NTFY_URL"], "Entrenamiento", "Prueba: los avisos del agente funcionan")'
  ```

- `journalctl -u homelab-coach-analyze.service -n 20 --no-pager` — one pass
  every 15 minutes, quiet when there is nothing new ("Deactivated
  successfully"); `systemctl show homelab-coach-analyze.service -p Result`
  gives `success`.
- After the next activity syncs: the reminder on the phone (or at 07:00),
  `homelab-log ver` lists it as waiting; after `homelab-log rpe N`, the file in
  `~/training/analyses/` and the "Análisis listo" push.
- `~/training/logs/analyze.log` — passes started by `homelab-log`.

## Undo

```sh
sudo systemctl disable --now homelab-coach-analyze.timer
sudo rm /etc/systemd/system/homelab-coach-analyze.{service,timer}
rm ~/.local/bin/homelab-log ~/.local/bin/homelab-coach-analyze
```

Remove `COACH_NTFY_URL` from `agent.conf` to stop the pushes only.
`~/training` keeps the analyses and the log; delete it only on purpose.
