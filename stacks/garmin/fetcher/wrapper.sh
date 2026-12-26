#!/bin/sh
# Entry point of the garmin-fetch container: runs the upstream fetcher only
# when it can work WITHOUT a password, and never lets a failure turn into a
# loop of login attempts.
#
# Rules (docs/GARMIN.md, "Why the fetcher never retries a login"):
#   0. Settings the guard does not accept (guard.py --check: an unknown name in
#      FETCH_SELECTION, a number out of range) -> HOLD, no marker, no traffic.
#   1. No usable token file  -> HOLD (no network traffic at all).
#   2. A hold marker exists  -> HOLD (a previous run failed; a human decides).
#   3. Wait up to NET_WAIT_SECONDS (180) for Garmin's API name to resolve; if
#      it does not, HOLD for "network" WITHOUT a marker (a restart tries again).
#   4. Run the fetcher with stdin closed and no credentials in the
#      environment. If the container is being stopped, stop it and exit
#      cleanly. If it exits on a NETWORK error (name resolution, unreachable,
#      refused, timeout — never a 401/403/429), try again after each of
#      NET_RETRY_DELAYS (30 60 120 s: a short window, the server's network is
#      normally stable), then HOLD for "network" without a marker. Any other
#      exit: write the marker and HOLD. A fetcher that had run for
#      NET_RETRY_RESET_SECONDS (600) gets the full set of retries again.
#   The fetcher runs inside guard.py, which stops it at the first 429/427, a
#   refused token or the daily limit of requests, and writes the marker itself.
#   No retry can send a password: the container has none; only the tokens.
#
# HOLD = log one line, then sleep forever. The container keeps running, so
# Docker's restart policy never starts a new attempt; the health check reports
# "unhealthy" while holding. A restart of the container (or of the machine)
# comes back to rule 1 or 2 and holds again.
#
# To release a hold: fix the cause, do a new first login if needed
# (docs/GARMIN.md), delete the marker, restart the container.
set -u

TOKEN_DIR=${TOKEN_DIR:-/home/appuser/.garminconnect}
TOKEN_FILE="$TOKEN_DIR/garmin_tokens.json"
MARKER="$TOKEN_DIR/fetcher.hold"
STATE=/tmp/hold-reason
GUARD=${FETCHER_GUARD:-/usr/local/bin/garmin-fetch-guard}
GUARD_REASON=/tmp/guard-reason

log() { printf '%s garmin-fetch-wrapper: %s\n' "$(date -u +%FT%TZ)" "$*"; }

hold() {
  log "HOLD: $1"
  log "no further attempts will be made; see docs/GARMIN.md to release the hold"
  printf '%s\n' "$1" >"$STATE"
  # sleep in a loop of long naps rather than 'sleep infinity', so the
  # container still stops promptly on SIGTERM (trap below).
  trap 'exit 0' TERM INT
  while :; do sleep 3600 & wait $!; done
}

rm -f "$STATE" "$GUARD_REASON"

# Credentials must never reach the fetcher: drop them even if someone added
# them to the environment by mistake (the upstream code would use them).
unset GARMINCONNECT_EMAIL GARMINCONNECT_BASE64_PASSWORD GARMINTOKENS

if ! python -I "$GUARD" --check; then
  hold "$(cat "$GUARD_REASON" 2>/dev/null || echo "configuration: the settings check failed")"
fi

# Every check below only looks at local files; a failing one holds without any
# network traffic. The messages say which case it is, never what the file holds.
# Folder first: if this user cannot enter it, neither the marker nor the token
# file can be seen, and "missing" would be a misleading answer.
if [ ! -d "$TOKEN_DIR" ] || [ ! -x "$TOKEN_DIR" ]; then
  hold "token folder $TOKEN_DIR cannot be accessed by uid $(id -u) (permissions; it must belong to 1000)"
fi

if [ -e "$MARKER" ]; then
  hold "marker $MARKER present (a previous run stopped)"
fi

if [ ! -e "$TOKEN_FILE" ]; then
  hold "no token file at $TOKEN_FILE (do the first login once: docs/GARMIN.md)"
fi
if [ ! -r "$TOKEN_FILE" ]; then
  hold "token file $TOKEN_FILE cannot be read by uid $(id -u) (permissions; it must belong to 1000, mode 600)"
fi

# The token file must parse and hold a DI access token, a refresh token and
# the client id. Checked locally with Python; nothing is printed from the file.
if ! python -I -c '
import json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as f:
        data = json.load(f)
except Exception:
    sys.exit(1)
ok = isinstance(data, dict) and all(isinstance(data.get(k), str) and data.get(k) for k in ("di_token", "di_refresh_token", "di_client_id"))
sys.exit(0 if ok else 1)
' "$TOKEN_FILE" 2>/dev/null; then
  hold "token file $TOKEN_FILE has invalid content (not JSON with di_token, di_refresh_token and di_client_id; do the first login again: docs/GARMIN.md)"
fi

CHECK_HOST=${GARMIN_CHECK_HOST:-connectapi.garmin.com}
NET_WAIT=${NET_WAIT_SECONDS:-180}
RETRY_DELAYS=${NET_RETRY_DELAYS:-30 60 120}
RESET_AFTER=${NET_RETRY_RESET_SECONDS:-600}
TAIL=/tmp/fetcher.tail
RUNNER=${FETCHER_RUNNER:-/usr/local/bin/garmin-fetch-runner}

resolves() { python -I -c 'import socket, sys; socket.getaddrinfo(sys.argv[1], 443)' "$CHECK_HOST" >/dev/null 2>&1; }

# wait_for_dns <seconds>: true as soon as the name resolves, false after <seconds>.
wait_for_dns() {
  waited=0
  until resolves; do
    [ "$stopping" -eq 0 ] || return 1
    [ "$waited" -ge "$1" ] && return 1
    sleep 5; waited=$((waited + 5))
  done
  [ "$waited" -eq 0 ] || log "name resolution works after ${waited} s"
  return 0
}

# The fetcher's last lines show a network failure, and not a refusal or a
# rate limit (retrying those would make them worse).
network_failure() {
  [ -f "$TAIL" ] || return 1
  grep -qiE '\b(401|403|429)\b|Too Many Requests|Unauthorized|Forbidden' "$TAIL" && return 1
  grep -qiE 'NameResolutionError|Temporary failure in name resolution|Failed to resolve|Name or service not known|Network is unreachable|No route to host|Connection refused|Connection reset|NewConnectionError|ConnectTimeout|Read timed out' "$TAIL"
}

# In the background, so this shell (PID 1) can act on `docker stop` or a
# shutdown: pass the signal on and leave WITHOUT a hold marker — being stopped
# is not a failure. In the foreground the signal waited for the fetcher, and
# Docker killed both after 10 s.
stopping=0
child=
trap 'stopping=1; [ -z "$child" ] || kill -TERM "$child" 2>/dev/null' TERM INT
stopped() {
  [ -z "$child" ] || wait "$child" 2>/dev/null
  log "stopped by a signal (docker stop or shutdown); no hold marker written"
  exit 0
}

if ! wait_for_dns "$NET_WAIT"; then
  [ "$stopping" -eq 0 ] || stopped
  hold "network: $CHECK_HOST does not resolve after ${NET_WAIT} s; no hold marker (a restart tries again)"
fi

# shellcheck disable=SC2086  # the delays are a list of words on purpose
set -- $RETRY_DELAYS
while :; do
  log "token file present; starting the fetcher (stdin closed, no credentials in the environment)"
  started=$(date +%s)
  rm -f "$TAIL"
  python -I "$RUNNER" "$TAIL" python -I "$GUARD" garmin_grafana/garmin_fetch.py </dev/null &
  child=$!
  wait "$child"
  rc=$?
  [ "$stopping" -eq 0 ] || stopped
  child=
  if [ -s "$GUARD_REASON" ]; then
    hold "$(cat "$GUARD_REASON")"   # stopped on purpose; the guard wrote the marker
  fi
  ran=$(( $(date +%s) - started ))
  network_failure || break
  if [ "$ran" -ge "$RESET_AFTER" ]; then
    # shellcheck disable=SC2086
    set -- $RETRY_DELAYS            # it had been working: a fresh set of retries
  fi
  if [ $# -eq 0 ]; then
    hold "network: the fetcher kept failing on network errors (last exit code $rc); no hold marker (a restart tries again)"
  fi
  log "fetcher exited with code $rc after ${ran} s on a network error; trying again in $1 s ($(( $# - 1 )) more after that)"
  sleep "$1" &
  child=$!
  wait "$child"
  [ "$stopping" -eq 0 ] || stopped
  child=
  shift
done
trap - TERM INT

# Any exit means something the fetcher could not handle by itself (expired or
# refused session, unexpected error). Never start again automatically.
umask 077
printf 'stopped=%s exit_code=%s\n' "$(date -u +%FT%TZ)" "$rc" >"$MARKER" 2>/dev/null \
  || log "could not write $MARKER (read-only?)"
hold "fetcher exited with code $rc"
