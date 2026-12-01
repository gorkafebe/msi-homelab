# 19 — The local training agent: `homelab-ask`

**Status:** verified on the server (2026-12-01): InfluxDB recreated with its
socket (the fetcher was not restarted), `agent.conf` made without printing
the password, a first question on the real data answered in 18 s through the
socket and the read-only account — correctly saying there were no data for
the dates asked — and `~/training` in the nightly backup and the restore
test. Before that, on invented data: the command end to end and the
evaluation ([ROADMAP_LOCAL_LLM.md](../ROADMAP_LOCAL_LLM.md)). Design:
[ROADMAP_LOCAL_LLM.md](../ROADMAP_LOCAL_LLM.md),
[decision 0034](../decisions/0034-influxdb-unix-socket-for-agent.md), code in
[stacks/coach/](../../stacks/coach/).

## Goal

Ask questions about your own training data from an SSH session —
`homelab-ask "¿cuántos km llevo este mes?"` — answered by a language model
that runs on the server, with no network, and can only read through fixed
tools. Not medical advice.

## Requirements

- The Garmin module running ([page 14](14-garmin.md)).
- About 6 GB of free RAM while a question runs (model 3 GB + its working
  memory); the model is stopped after each question.
- `jq` and `flock` on the host (`flock` is part of util-linux).

## Steps

1. **The model**, once (3.0 GB), checked against its published SHA256:

   ```sh
   mkdir -p ~/llm/models && cd ~/llm/models
   curl -fL -o Qwen3.5-4B-Q4_K_M.gguf \
     https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF/resolve/main/Qwen3.5-4B-Q4_K_M.gguf
   echo "217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14  Qwen3.5-4B-Q4_K_M.gguf" | sha256sum -c
   chmod 444 Qwen3.5-4B-Q4_K_M.gguf
   ```

2. **InfluxDB's Unix socket.** Recreate InfluxDB with the new settings (the
   fetcher loses it for a few seconds and carries on):

   ```sh
   cd <repo>/stacks/monitoring
   docker compose -p <project> --env-file ../../.env -f compose.yaml -f ../garmin/compose.garmin.yaml up -d influxdb
   docker compose -p <project> --env-file ../../.env -f compose.yaml -f ../garmin/compose.garmin.yaml ps -a influxdb influxdb-socket-dir
   docker exec <project>-influxdb-1 ls -l /run/influxdb/        # influxdb.sock, owner influxdb
   ```

   `influxdb-socket-dir` shows **Exited (0)**: correct, it is a one-shot.

3. **Settings** in `~/.config/homelab/agent.conf`, mode 600. The read-only
   password is copied from `.env` without printing it:

   ```sh
   cd <repo>
   umask 077
   awk -F= 'NR==FNR { if ($1 == "INFLUXDB_READ_PASSWORD") pw = substr($0, length($1) + 2); next }
            $1 == "INFLUXDB_READ_PASSWORD" { print $1 "=" pw; next } { print }' \
       .env stacks/coach/agent.conf.example > ~/.config/homelab/agent.conf
   sed -i "s#^COACH_INFLUX_VOLUME=.*#COACH_INFLUX_VOLUME=<project>_influxdb-socket#;
           s#^COACH_MODELS_DIR=.*#COACH_MODELS_DIR=$HOME/llm/models#" ~/.config/homelab/agent.conf
   chmod 600 ~/.config/homelab/agent.conf
   grep -v PASSWORD ~/.config/homelab/agent.conf        # check the other keys
   ```

   No new secret to keep: it is the password already in `.env` and in the
   password store ([page 17](17-password-store.md)).

4. **The command** on your `PATH`:

   ```sh
   mkdir -p ~/.local/bin && ln -sf <repo>/stacks/coach/bin/homelab-ask ~/.local/bin/homelab-ask
   ```

5. **Back up `~/training`** (questions and answers, the manual log, later the
   analyses and plans): **add** `$HOME/training` to `EXTRA_DIRS` in
   `~/.config/homelab/backup.conf` ([page 15](15-backups.md)), space-separated,
   keeping what is there — e.g. `EXTRA_DIRS="$HOME/.password-store $HOME/training"`.
   The folder must exist (the first question creates it), or the nightly
   backup stops. Check with both jobs by hand, as on page 15.

## Verify

```sh
homelab-ask --debug "¿Qué datos hay de las dos últimas semanas?"
```

- The first question also prepares the model's prompt cache ("solo la primera
  vez"), about 40 s more.
- A question about days without data must say so ("No hay datos …"), with the
  date of the last data point.
- With `--debug`: the tools called, time and tokens. A typical question takes
  15–50 s.
- `ls -l ~/training/ask/` — one Markdown file per month, mode 600.
- No network for the agent: `docker ps` while a question runs shows the model
  container with no ports; `docker inspect -f '{{.HostConfig.NetworkMode}}' <name>`
  prints `none`.

## What it does, step by step

1. Takes a lock, so only one model runs at a time (a background job waits).
2. Starts `llama-server` (pinned image, `--network none`, read-only, your uid)
   on a Unix socket in `~/.local/state/homelab-coach/run/`.
3. Restores the saved prompt prefix from `~/.local/state/homelab-coach/cache/`
   (about 250 MB per model; it holds the processed instructions and tool
   definitions, no personal data), or makes it the first time.
4. Runs the agent (pinned Python image, `--network none`, read-only) with
   `agent.conf`, the InfluxDB socket volume and `~/training` mounted read-only.
   The model may call tools up to 6 times; the first call is compulsory.
5. Checks every number of the answer against the tool results. If one is not
   there, asks the model once to fix it; if it is still not there, the answer
   is shown with **⚠ cifras no verificadas**.
6. Stops the model; appends the question and answer to
   `~/training/ask/YYYY-MM.md` and the queries to `~/training/logs/queries.jsonl`.

## Undo

```sh
rm ~/.local/bin/homelab-ask ~/.config/homelab/agent.conf
rm -r ~/.local/state/homelab-coach            # sockets and prompt cache
```

`~/training` holds your history: delete it only on purpose. To remove the
socket from InfluxDB, revert the change in `stacks/garmin/compose.garmin.yaml`,
recreate InfluxDB as in step 2, and remove the `<project>_influxdb-socket`
volume.
