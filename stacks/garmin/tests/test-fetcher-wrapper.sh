#!/bin/sh
# Offline tests of the garmin-fetch wrapper (stacks/garmin/fetcher/wrapper.sh).
#
#   stacks/garmin/tests/test-fetcher-wrapper.sh      (make garmin-test)
#
# Nothing here can reach Garmin or any other machine:
#   * a throwaway InfluxDB runs with --network none (only a loopback interface);
#   * the fetcher shares THAT network namespace (--network container:...), so
#     it sees InfluxDB on 127.0.0.1 and has no route, no DNS and no other
#     interface; the script prints the interfaces and routes to prove it;
#   * no Docker volume is created: tokens live in a temporary folder, InfluxDB
#     data in a tmpfs. Every container is removed at the end.
#
# The token folders are prepared by a network-less helper container that sets
# the owner to uid 1000 (the fetcher's user), so the result does not depend on
# the uid of whoever runs the tests (1000 on a laptop, 1001 on GitHub's
# runners). The helper also reads the marker and cleans up, for the same reason.
#
# Cases (all must end in HOLD, with the process idle and no loop):
#   1. no token file;
#   2. a structurally valid but FAKE token file, and no network: Garmin's name
#      never resolves, so the wrapper waits (6 s here, 180 s for real) and
#      holds for "network" WITHOUT starting the fetcher and without a marker;
#   3. restart of the container from case 2 (simulated reboot): waits and
#      holds for "network" again, still without starting the fetcher;
#   4. restart of the container from case 1: holds again;
#   5. a token folder and file owned by another user (1001, modes 700/600):
#      what happened on GitHub's runners before the helper existed;
#   6. a token file with invalid content;
#   7. a readable folder with a token file the fetcher's user cannot read;
#   8. `docker stop` while the fetcher runs (a stand-in that only sleeps):
#      the container must stop within seconds, exit 0, write no marker.
# Cases 9-13 replace the fetcher with stand-ins and make the name check use
# "localhost" (resolves without a network), with retries of 1 s:
#   9. exits on a network error every time: 3 runs, then a "network" hold,
#      no marker;
#  10. exits on a refused session (401): 1 run, marker, hold;
#  11. exits on a rate limit (429): 1 run, marker, hold (no retry);
#  12. a network error once, then runs: recovers, no hold;
#  13. `docker stop` during the wait for name resolution: stops in seconds;
#  14. an unknown name in FETCH_SELECTION: holds with the name in the message,
#      nothing started, no marker;
#  15. the fetcher asks for a password login with stored tokens only: the
#      guard stops it, writes the marker, and a restart holds without a run.
#
# ok() and ko() always succeed, so "test && ok || ko" is a safe if/else here.
# shellcheck disable=SC2015
set -eu

IMAGE=${IMAGE:-msi-homelab/garmin-fetch:2e9ecadb-g1}
INFLUX_IMAGE="influxdb:1.11.8@sha256:300a2bb2fd9d66c476c4bd7ca3ce6135d485151cce19b605ef7ab2a000fa1845"
HELPER_IMAGE="busybox:1.37.0@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec"
P=msi-verify-garmin-test
WAIT=${WAIT:-25}
profile=$(CDPATH='' cd -- "$(dirname -- "$0")/../profiles" && pwd)/fenix8.env
work=$(mktemp -d)
# 18 random bytes as hex. od reads exactly that many bytes, so there is no
# "tr | head" pipe whose writer gets SIGPIPE (ignored on some CI runners).
pw=$(od -An -N18 -tx1 /dev/urandom | tr -d ' \n')
fails=0
# Stand-ins for the upstream fetcher (cases 8-12).
stubs=$(mktemp -d)
# guard.py runs them, so they have the shape it expects: iter_days() and a main block.
stub() { printf 'import os, sys, time\ndef iter_days(a, b):\n    return []\nif __name__ == "__main__":\n%s\n' "$2" >"$stubs/$1.py"; }
stub sleep '    time.sleep(3600)'
stub neterror '    print("requests.exceptions.ConnectionError: NameResolutionError: Failed to resolve connectapi.garmin.com (Temporary failure in name resolution)")
    sys.exit(1)'
stub auth '    print("garminconnect.exceptions.GarminConnectAuthenticationError: 401 Client Error: Unauthorized")
    sys.exit(1)'
stub ratelimit '    print("urllib3.exceptions.MaxRetryError: Max retries exceeded (Caused by ResponseError(too many 429 error responses))")
    sys.exit(1)'
stub recover '    if not os.path.exists("/tmp/stub-ran"):
        open("/tmp/stub-ran", "w").close()
        print("NameResolutionError: Failed to resolve connectapi.garmin.com")
        sys.exit(1)
    time.sleep(3600)'
stub guard '    from garminconnect.client import Client
    Client().login("nobody", "nothing")'
chmod 755 "$stubs"; chmod 644 "$stubs"/*.py

# Run a command as root in a network-less helper with $work mounted at /w.
helper() { docker run --rm -i --network none -v "$work:/w" "$HELPER_IMAGE" sh -c "$1"; }

cleanup() {
  docker rm -f "$P-influx" "$P-notokens" "$P-faketokens" "$P-unreadable" "$P-invalid" "$P-unreadfile" "$P-stop" \
    "$P-neterror" "$P-auth" "$P-ratelimit" "$P-recover" "$P-stopwait" "$P-config" "$P-guard" >/dev/null 2>&1 || true
  rm -rf "$stubs"
  # Files belong to uid 1000/1001: remove them from inside the helper first.
  helper 'rm -rf /w/*' >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT INT TERM

ok() { printf 'PASS %s\n' "$*"; }
ko() { printf 'FAIL %s\n' "$*"; fails=$((fails + 1)); }

holding() { docker exec "$1" sh -c 'test -f /tmp/hold-reason'; }
hold_reason() { docker exec "$1" cat /tmp/hold-reason 2>/dev/null || true; }
python_running() {
  # Any process whose command line runs the upstream fetcher?
  docker exec "$1" sh -c 'for c in /proc/[0-9]*/cmdline; do tr "\0" " " <"$c"; echo; done' \
    | grep -q 'garmin_fetch.py'
}
# Wait until every named container holds, at most $WAIT seconds. A hold is final
# (the wrapper only sleeps after it), so checking right after it is safe.
wait_hold() {
  end=$(( $(date +%s) + WAIT ))
  for c in "$@"; do
    until holding "$P-$c" 2>/dev/null; do [ "$(date +%s)" -lt "$end" ] || return 0; sleep 0.5; done
  done
}
# wait_log <case> <text> <times>: the same, for a line in the log.
wait_log() {
  end=$(( $(date +%s) + WAIT ))
  until [ "$(count_log "$P-$1" "$2")" -ge "$3" ]; do [ "$(date +%s)" -lt "$end" ] || return 0; sleep 0.5; done
}
count_log() { docker logs "$1" 2>&1 | grep -c -e "$2" || true; }

# make_tokens <folder> <owner uid> <file mode> : JSON from stdin -> /w/<folder>/garmin_tokens.json
make_tokens() {
  helper "mkdir -p /w/$1 && cat >/w/$1/garmin_tokens.json && chown -R $2:$2 /w/$1 && chmod 700 /w/$1 && chmod $3 /w/$1/garmin_tokens.json"
}

echo "== throwaway InfluxDB, --network none"
docker run -d --name "$P-influx" --network none --tmpfs /var/lib/influxdb:uid=1500,gid=1500 \
  -e INFLUXDB_HTTP_BIND_ADDRESS=127.0.0.1:18086 -e INFLUXDB_BIND_ADDRESS=127.0.0.1:18088 \
  -e INFLUXDB_HTTP_AUTH_ENABLED=true -e INFLUXDB_HTTP_LOG_ENABLED=false -e INFLUXDB_REPORTING_DISABLED=true \
  -e INFLUXDB_DB=GarminStats -e INFLUXDB_ADMIN_USER=admin -e INFLUXDB_ADMIN_PASSWORD="$pw" \
  -e INFLUXDB_WRITE_USER=garmin_writer -e INFLUXDB_WRITE_USER_PASSWORD="$pw" \
  "$INFLUX_IMAGE" >/dev/null
i=0; until docker exec "$P-influx" curl -sf -o /dev/null http://127.0.0.1:18086/ping 2>/dev/null; do
  i=$((i + 1)); [ "$i" -lt 60 ] || { echo "InfluxDB did not start"; exit 1; }; sleep 1; done
echo "network mode of InfluxDB: $(docker inspect -f '{{.HostConfig.NetworkMode}}' "$P-influx")"

run_fetcher() {
  # $1 = container name, $2 = token folder under $work, then extra docker options
  name=$1; folder=$2; shift 2
  docker run -d --name "$name" --network "container:$P-influx" "$@" \
    --user 1000:1000 --cap-drop ALL --read-only --security-opt no-new-privileges:true --tmpfs /tmp:size=16m \
    -v "$work/$folder:/home/appuser/.garminconnect" -e NET_WAIT_SECONDS=6 \
    -e INFLUXDB_HOST=127.0.0.1 -e INFLUXDB_PORT=18086 -e INFLUXDB_USERNAME=garmin_writer \
    -e INFLUXDB_PASSWORD="$pw" -e INFLUXDB_DATABASE=GarminStats \
    --env-file "$profile" -e TOKEN_DIR=/home/appuser/.garminconnect -e USER_TIMEZONE=UTC \
    "$IMAGE" >/dev/null
}

# Token folders, all prepared by the helper (owner 1000 unless the case says otherwise).
helper 'mkdir -p /w/none && chown 1000:1000 /w/none && chmod 700 /w/none'
# Fake JWT-looking strings with an expiry far in the future; not real tokens.
fake_jwt="eyJhbGciOiJub25lIn0.$(printf '{"exp":4102444800,"client_id":"FAKE"}' | base64 | tr -d '=\n' | tr '/+' '_-').fake"
fake_json=$(printf '{"di_token": "%s", "di_refresh_token": "fake-refresh", "di_client_id": "FAKE_CLIENT"}' "$fake_jwt")
printf '%s\n' "$fake_json" | make_tokens fake 1000 600
printf '%s\n' "$fake_json" | make_tokens unreadable 1001 600
printf '%s\n' '{"di_token": "", "note": "not a token file"}' | make_tokens invalid 1000 600
printf '%s\n' "$fake_json" | make_tokens unreadfile 1000 600
helper 'chown 1001:1001 /w/unreadfile/garmin_tokens.json'
for f in stop neterror auth ratelimit recover stopwait config guard; do printf '%s\n' "$fake_json" | make_tokens $f 1000 600; done

echo "== cases 1, 2, 5, 6, 7 start together"
run_fetcher "$P-notokens" none
run_fetcher "$P-faketokens" fake
run_fetcher "$P-unreadable" unreadable
run_fetcher "$P-invalid" invalid
run_fetcher "$P-unreadfile" unreadfile
echo "network mode of the fetcher: $(docker inspect -f '{{.HostConfig.NetworkMode}}' "$P-notokens")"
echo "interfaces seen by the fetcher: $(docker exec "$P-notokens" ls /sys/class/net | tr '\n' ' ')"
echo "routes seen by the fetcher (header only = none): $(docker exec "$P-notokens" cat /proc/net/route | wc -l) line(s)"
wait_hold notokens faketokens unreadable invalid unreadfile

echo "== case 1: no token file"
holding "$P-notokens" && ok "1 holds" || ko "1 not holding"
hold_reason "$P-notokens" | grep -q '^no token file' && ok "1 reason: no token file" || ko "1 reason: $(hold_reason "$P-notokens")"
python_running "$P-notokens" && ko "1 fetcher process running" || ok "1 fetcher never started"
[ "$(count_log "$P-notokens" 'starting the fetcher')" -eq 0 ] && ok "1 no start in log" || ko "1 started"

echo "== case 2: fake (structurally valid) token file, no network"
holding "$P-faketokens" && ok "2 holds" || ko "2 not holding"
hold_reason "$P-faketokens" | grep -q '^network:' && ok "2 reason: $(hold_reason "$P-faketokens")" || ko "2 reason: $(hold_reason "$P-faketokens")"
[ -z "$(helper 'cat /w/fake/fetcher.hold 2>/dev/null' || true)" ] && ok "2 no hold marker (a restart tries again)" || ko "2 marker written"
[ "$(count_log "$P-faketokens" 'starting the fetcher')" -eq 0 ] && ok "2 fetcher never started (no request at all)" || ko "2 fetcher started"

echo "== case 5: token folder and file owned by uid 1001 (the CI situation)"
holding "$P-unreadable" && ok "5 holds" || ko "5 not holding"
hold_reason "$P-unreadable" | grep -q 'folder .* cannot be accessed' && ok "5 reason: $(hold_reason "$P-unreadable")" || ko "5 reason: $(hold_reason "$P-unreadable")"
[ "$(count_log "$P-unreadable" 'starting the fetcher')" -eq 0 ] && ok "5 never started" || ko "5 started"

echo "== case 6: token file with invalid content"
holding "$P-invalid" && ok "6 holds" || ko "6 not holding"
hold_reason "$P-invalid" | grep -q 'invalid content' && ok "6 reason: invalid content" || ko "6 reason: $(hold_reason "$P-invalid")"
[ "$(count_log "$P-invalid" 'starting the fetcher')" -eq 0 ] && ok "6 never started" || ko "6 started"

echo "== case 7: readable folder, token file owned by uid 1001 (mode 600)"
holding "$P-unreadfile" && ok "7 holds" || ko "7 not holding"
hold_reason "$P-unreadfile" | grep -q 'file .* cannot be read' && ok "7 reason: $(hold_reason "$P-unreadfile")" || ko "7 reason: $(hold_reason "$P-unreadfile")"
[ "$(count_log "$P-unreadfile" 'starting the fetcher')" -eq 0 ] && ok "7 never started" || ko "7 started"

echo "== cases 3 and 4: restarts (simulated reboot)"
docker restart "$P-faketokens" "$P-notokens" >/dev/null
wait_hold notokens faketokens
holding "$P-faketokens" && ok "3 holds after restart" || ko "3 not holding"
hold_reason "$P-faketokens" | grep -q '^network:' && ok "3 reason: network again" || ko "3 reason: $(hold_reason "$P-faketokens")"
starts=$(count_log "$P-faketokens" 'starting the fetcher')
[ "$starts" -eq 0 ] && ok "3 fetcher still never started" || ko "3 started ($starts)"
[ "$(docker inspect -f '{{.RestartCount}}' "$P-faketokens")" -eq 0 ] && ok "3 Docker restart count 0" || ko "3 restart count"
holding "$P-notokens" && ok "4 holds after restart" || ko "4 not holding"
[ "$(count_log "$P-notokens" 'starting the fetcher')" -eq 0 ] && ok "4 never started" || ko "4 started"

echo "== case 8: docker stop while the fetcher runs"
stub_run() {
  # $1 = case name (container and token folder), $2 = stand-in, then extra docker options
  name=$1; s=$2; shift 2
  docker run -d --name "$P-$name" --network none "$@" \
    --user 1000:1000 --cap-drop ALL --read-only --security-opt no-new-privileges:true --tmpfs /tmp:size=16m \
    -v "$work/$name:/home/appuser/.garminconnect" -v "$stubs/$s.py:/app/garmin_grafana/garmin_fetch.py:ro" \
    --env-file "$profile" -e TOKEN_DIR=/home/appuser/.garminconnect -e GARMIN_CHECK_HOST=localhost -e NET_RETRY_DELAYS="1 1" \
    "$IMAGE" >/dev/null
}
stub_run stop sleep
wait_log stop 'starting the fetcher' 1; sleep 1
python_running "$P-stop" && ok "8 fetcher running" || ko "8 fetcher not running"
t0=$(date +%s); docker stop "$P-stop" >/dev/null; t1=$(date +%s)
[ $((t1 - t0)) -lt 5 ] && ok "8 stopped in $((t1 - t0)) s" || ko "8 stop took $((t1 - t0)) s (killed after the timeout?)"
[ "$(docker inspect -f '{{.State.ExitCode}}' "$P-stop")" -eq 0 ] && ok "8 exit code 0" || ko "8 exit code $(docker inspect -f '{{.State.ExitCode}}' "$P-stop")"
[ -z "$(helper 'cat /w/stop/fetcher.hold 2>/dev/null' || true)" ] && ok "8 no hold marker" || ko "8 hold marker written"
[ "$(count_log "$P-stop" 'stopped by a signal')" -eq 1 ] && ok "8 logged the stop" || ko "8 no stop line in the log"

echo "== cases 9-13 start together (stand-ins; name check on localhost; retries after 1 s)"
stub_run neterror neterror
stub_run auth auth
stub_run ratelimit ratelimit
stub_run recover recover
stub_run config sleep -e FETCH_SELECTION=heartrate,sleeep
stub_run guard guard
docker run -d --name "$P-stopwait" --network none --user 1000:1000 --cap-drop ALL --read-only \
  --security-opt no-new-privileges:true --tmpfs /tmp:size=16m -v "$work/stopwait:/home/appuser/.garminconnect" \
  --env-file "$profile" -e TOKEN_DIR=/home/appuser/.garminconnect -e NET_WAIT_SECONDS=180 "$IMAGE" >/dev/null
wait_hold neterror auth ratelimit config guard
wait_log recover 'starting the fetcher' 2; sleep 1

echo "== case 9: network error every time"
holding "$P-neterror" && ok "9 holds" || ko "9 not holding"
hold_reason "$P-neterror" | grep -q '^network: the fetcher kept failing' && ok "9 reason: network" || ko "9 reason: $(hold_reason "$P-neterror")"
starts=$(count_log "$P-neterror" 'starting the fetcher')
[ "$starts" -eq 3 ] && ok "9 three runs (first + 2 retries)" || ko "9 runs: $starts"
[ -z "$(helper 'cat /w/neterror/fetcher.hold 2>/dev/null' || true)" ] && ok "9 no hold marker" || ko "9 marker written"

echo "== case 10: refused session (401)"
holding "$P-auth" && ok "10 holds" || ko "10 not holding"
[ "$(count_log "$P-auth" 'starting the fetcher')" -eq 1 ] && ok "10 one run, no retry" || ko "10 runs: $(count_log "$P-auth" 'starting the fetcher')"
[ -n "$(helper 'cat /w/auth/fetcher.hold 2>/dev/null' || true)" ] && ok "10 hold marker written" || ko "10 no marker"

echo "== case 11: rate limit (429)"
holding "$P-ratelimit" && ok "11 holds" || ko "11 not holding"
[ "$(count_log "$P-ratelimit" 'starting the fetcher')" -eq 1 ] && ok "11 one run, no retry" || ko "11 runs: $(count_log "$P-ratelimit" 'starting the fetcher')"
[ -n "$(helper 'cat /w/ratelimit/fetcher.hold 2>/dev/null' || true)" ] && ok "11 hold marker written" || ko "11 no marker"

echo "== case 12: a network error once, then running"
holding "$P-recover" && ko "12 holding" || ok "12 not holding"
python_running "$P-recover" && ok "12 fetcher running after one retry" || ko "12 fetcher not running"
[ "$(count_log "$P-recover" 'starting the fetcher')" -eq 2 ] && ok "12 two runs" || ko "12 runs: $(count_log "$P-recover" 'starting the fetcher')"

echo "== case 13: docker stop while waiting for name resolution"
t0=$(date +%s); docker stop "$P-stopwait" >/dev/null; t1=$(date +%s)
[ $((t1 - t0)) -lt 8 ] && ok "13 stopped in $((t1 - t0)) s" || ko "13 stop took $((t1 - t0)) s"
[ "$(docker inspect -f '{{.State.ExitCode}}' "$P-stopwait")" -eq 0 ] && ok "13 exit code 0" || ko "13 exit code $(docker inspect -f '{{.State.ExitCode}}' "$P-stopwait")"
[ "$(count_log "$P-stopwait" 'starting the fetcher')" -eq 0 ] && ok "13 fetcher never started" || ko "13 started"

echo "== case 14: unknown measurement name"
holding "$P-config" && ok "14 holds" || ko "14 not holding"
hold_reason "$P-config" | grep -q "^configuration: .*'sleeep'" && ok "14 reason: $(hold_reason "$P-config")" || ko "14 reason: $(hold_reason "$P-config")"
[ "$(count_log "$P-config" 'starting the fetcher')" -eq 0 ] && ok "14 never started" || ko "14 started"
[ -z "$(helper 'cat /w/config/fetcher.hold 2>/dev/null' || true)" ] && ok "14 no hold marker" || ko "14 marker written"

echo "== case 15: stopped by the guard"
holding "$P-guard" && ok "15 holds" || ko "15 not holding"
hold_reason "$P-guard" | grep -q 'password login.*not before' && ok "15 reason: $(hold_reason "$P-guard")" || ko "15 reason: $(hold_reason "$P-guard")"
helper 'cat /w/guard/fetcher.hold' | grep -q 'exit_code=75 reason=a password login' && ok "15 marker with the reason" || ko "15 marker"
docker restart "$P-guard" >/dev/null; wait_hold guard
[ "$(count_log "$P-guard" 'starting the fetcher')" -eq 1 ] && ok "15 a restart does not run it again" || ko "15 runs: $(count_log "$P-guard" 'starting the fetcher')"

echo "== wrapper logs"
for c in notokens faketokens unreadable invalid unreadfile neterror auth ratelimit; do
  docker logs "$P-$c" 2>&1 | grep 'garmin-fetch-wrapper: HOLD' | sed "s/^/   [$c] /"
done

if [ "$fails" -ne 0 ]; then echo "WRAPPER TESTS FAILED ($fails)"; exit 1; fi
echo "WRAPPER TESTS OK"
