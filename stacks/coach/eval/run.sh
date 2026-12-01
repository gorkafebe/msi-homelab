#!/bin/sh
# Model evaluation over invented data. For each model and each question:
# start llama-server (no network, Unix socket), ask, stop it — the same
# start-per-question cost the real command will have — then wait for the CPU
# to cool down so the "CPU hot" alert (> 90 °C for 10 min) is not reached.
#
#   stacks/coach/eval/run.sh <models dir> <results dir> <threads> <model.gguf>...
#
# Needs Prometheus on 127.0.0.1:9090 for the temperature (read-only queries).
set -eu

here="$(cd "$(dirname "$0")/.." && pwd)"
models="$1"; results="$2"; threads="$3"; shift 3
LLAMA_IMAGE=ghcr.io/ggml-org/llama.cpp:server-b12464@sha256:5b43086e3ba7ea5794d72904654f6cd41224a9b1c6ac0398f4940ee380d30f23
INFLUX_IMAGE=influxdb:1.11.8@sha256:300a2bb2fd9d66c476c4bd7ca3ce6135d485151cce19b605ef7ab2a000fa1845
PYTHON_IMAGE=python:3.14.2-alpine3.23@sha256:31da4cb527055e4e3d7e9e006dffe9329f84ebea79eaca0a1f1c27ce61e40ca5
PROM=http://127.0.0.1:9090
lockdir="${XDG_STATE_HOME:-$HOME/.local/state}/homelab-coach"

temp() {
    curl -s --data-urlencode 'query=max(node_hwmon_temp_celsius{chip="platform_coretemp_0",sensor="temp1"})' \
        "$PROM/api/v1/query" | jq -r '.data.result[0].value[1] // "0"' | cut -d. -f1
}
cooldown() { i=0; while [ "$(temp)" -ge "${COOL_BELOW:-60}" ] && [ $i -lt 60 ]; do sleep 5; i=$((i+1)); done; }

id=$$
influx="coach-eval-influx-$id"; llama="coach-eval-llama-$id"
isock="coach-eval-isock-$id"; lsock="coach-eval-lsock-$id"; cvol="coach-eval-cache-$id"
cleanup() {
    docker rm -f "$influx" "$llama" >/dev/null 2>&1 || true
    docker volume rm "$isock" "$lsock" "$cvol" >/dev/null 2>&1 || true
}
trap cleanup EXIT INT TERM

COACH_EVAL_ADMIN_PASSWORD="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
COACH_EVAL_READ_PASSWORD="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
export COACH_EVAL_ADMIN_PASSWORD COACH_EVAL_READ_PASSWORD

docker volume create "$isock" >/dev/null; docker volume create "$lsock" >/dev/null; docker volume create "$cvol" >/dev/null
docker run --rm --network none --user 0 -v "$isock:/i" -v "$lsock:/l" -v "$cvol:/c" --entrypoint sh "$INFLUX_IMAGE" \
    -c 'chown 1500:1500 /i && chown 1000:1000 /l /c'

INFLUXDB_ADMIN_PASSWORD="$COACH_EVAL_ADMIN_PASSWORD" INFLUXDB_READ_USER_PASSWORD="$COACH_EVAL_READ_PASSWORD" \
docker run -d --name "$influx" --network none \
    --tmpfs /var/lib/influxdb:uid=1500,gid=1500 -v "$isock:/i" \
    -e INFLUXDB_HTTP_AUTH_ENABLED=true -e INFLUXDB_REPORTING_DISABLED=true -e INFLUXDB_HTTP_LOG_ENABLED=false \
    -e INFLUXDB_HTTP_UNIX_SOCKET_ENABLED=true -e INFLUXDB_HTTP_BIND_SOCKET=/i/influxdb.sock \
    -e INFLUXDB_DB=GarminStats -e INFLUXDB_ADMIN_USER=admin -e INFLUXDB_ADMIN_PASSWORD \
    -e INFLUXDB_READ_USER=reader -e INFLUXDB_READ_USER_PASSWORD \
    "$INFLUX_IMAGE" >/dev/null

harness() {
    docker run --rm --network none --read-only --tmpfs /tmp --user 1000:1000 \
        -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONPATH=/app \
        -e COACH_EVAL_INFLUX=unix:///i/influxdb.sock -e COACH_EVAL_LLAMA=/l/llama.sock \
        -e COACH_EVAL_ADMIN_PASSWORD -e COACH_EVAL_READ_PASSWORD -e COACH_EVAL_MODEL \
        -v "$here:/app:ro" -v "$isock:/i" -v "$lsock:/l" -v "$results:/out" -w /app \
        "$PYTHON_IMAGE" python3 -m eval.harness "$@"
}

for _ in $(seq 1 60); do harness load >/dev/null 2>&1 && break; sleep 1; done
harness list > /dev/null
ids="${QUESTIONS:-$(harness list)}"

if [ -n "${RESCORE:-}" ]; then        # only re-check saved answers: RESCORE="dir1 dir2"
    for d in $RESCORE; do harness rescore "/out/$d"; done
    echo "RESCORE DONE"; exit 0
fi

start_llama() {
    # A socket file left by the previous server would make the bind fail.
    docker run --rm --network none --user 1000:1000 -v "$lsock:/l" --entrypoint rm "$PYTHON_IMAGE" -f /l/llama.sock
    docker run -d --name "$llama" --network none --read-only --user 1000:1000 \
        -v "$models:/models:ro" -v "$lsock:/l" -v "$cvol:/c" --entrypoint /app/llama "$LLAMA_IMAGE" \
        serve -m "/models/$1" --host /l/llama.sock -t "$threads" -c 16384 --no-webui \
        --reasoning off --slot-save-path /c --cache-ram 256 >/dev/null
    until docker exec "$llama" curl -sf --unix-socket /l/llama.sock http://x/health >/dev/null 2>&1; do
        docker inspect -f '{{.State.Running}}' "$llama" | grep -q true || { docker logs "$llama" | tail -5; exit 1; }
        sleep 0.3; done
}

for model in "$@"; do
    tag="$(basename "$model" .gguf)-t$threads"
    mkdir -p "$results/$tag"
    export COACH_EVAL_MODEL="$model"
    # Save the processed system prompt + tool definitions once per model.
    mkdir -p "$lockdir"; exec 9>"$lockdir/lock"; flock 9
    start_llama "$model"; harness prime; docker rm -f "$llama" >/dev/null
    flock -u 9
    for q in $ids; do
        cooldown
        # Share the agent's lock with homelab-ask/-plan: never two models in RAM.
        mkdir -p "$lockdir"; exec 9>"$lockdir/lock"; flock 9
        start="$(date +%s.%N)"
        # Optional: energy of each question (COACH_ENERGY_LOG set; never the panel's counters).
        [ -z "${COACH_ENERGY_LOG:-}" ] || tok="$(COACH_ENERGY_TEXTFILE=0 python3 -I "$here/host/energy.py" start)"
        start_llama "$model"
        load_s="$(echo "$(date +%s.%N) - $start" | bc | cut -c1-4)"
        # Watchdog: stop the model if the CPU stays above 90 °C for 3 minutes.
        ( hot=0; while docker inspect -f '{{.State.Running}}' "$llama" 2>/dev/null | grep -q true; do
              t="$(temp)"; echo "$t"
              if [ "$t" -gt 90 ]; then hot=$((hot+5)); else hot=0; fi
              if [ $hot -ge 180 ]; then echo "ABORT hot" >&2; docker kill "$llama" >/dev/null; fi
              sleep 5; done ) > "$results/$tag/$q.temps" &
        tp=$!
        printf '%s [load %ss] ' "$tag" "$load_s"
        harness ask "$q" "/out/$tag/$q.json" || echo "$q: harness error"
        docker rm -f "$llama" >/dev/null
        [ -z "${COACH_ENERGY_LOG:-}" ] || COACH_ENERGY_TEXTFILE=0 python3 -I "$here/host/energy.py" stop ask "$tok"
        wait $tp || true
        flock -u 9
        tmax="$(sort -n "$results/$tag/$q.temps" | tail -1)"
        echo "    load_s=$load_s max_temp=$tmax" >> "$results/$tag/summary.txt"
    done
done
echo "EVAL DONE"
