#!/bin/sh
# Container health as Prometheus metrics, every minute (host/systemd/
# homelab-health.timer; runbook page 18). Read-only: `docker inspect`.
#
#   scripts/container-health.sh
#
# Writes <textfile folder>/containers.prom:
#   homelab_container_healthy{name}        1 healthy (or running without a health
#                                          check), 0 unhealthy, restarting, or
#                                          stopped although it should run
#   homelab_container_restarts{name}       Docker's restart count
#   homelab_container_health_timestamp_seconds   when this ran
# Containers that are meant to stop (restart policy "no", e.g. one-shot jobs)
# are left out when they have exited.
#
# Then runs scripts/host-health.sh (boot, watchdog, failed units, disk).
#
# Optional dead man's switch: if ~/.config/homelab/health.conf sets
# HEARTBEAT_URL, it is fetched at every run, so an outside service notices
# when this machine stops reporting (decision 0033). It is sent only while
# Prometheus and Grafana — the alerting itself — answer their health checks;
# otherwise this run sends nothing, so a dead alerting stack is reported from
# outside too, after the service's grace time, which also lets a normal
# restart of Grafana pass without an alert (decision 0042). Nothing else is
# sent.
set -eu

root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
TEXTFILE_DIR="${TEXTFILE_DIR:-$root/stacks/monitoring/textfile}"
PROMETHEUS_HEALTH_URL="${PROMETHEUS_HEALTH_URL:-http://127.0.0.1:9090/-/healthy}"
GRAFANA_HEALTH_URL="${GRAFANA_HEALTH_URL:-http://127.0.0.1:3000/api/health}"
HEARTBEAT_URL=""
conf="$HOME/.config/homelab/health.conf"
# shellcheck disable=SC1090
[ -r "$conf" ] && . "$conf"

out="$TEXTFILE_DIR/containers.prom"
tmp="$TEXTFILE_DIR/.containers.prom.tmp.$$"
trap 'rm -f "$tmp"' EXIT

ids=$(docker ps -aq)
{
  echo "# HELP homelab_container_healthy 1 if the container is healthy or running without a health check, 0 if not."
  echo "# TYPE homelab_container_healthy gauge"
  echo "# HELP homelab_container_restarts Restarts counted by Docker for the container."
  echo "# TYPE homelab_container_restarts gauge"
  if [ -n "$ids" ]; then
    # shellcheck disable=SC2086
    docker inspect -f '{{.Name}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}} {{.HostConfig.RestartPolicy.Name}} {{.RestartCount}}' $ids \
      | sort | while read -r name status health policy restarts; do
        name=${name#/}
        case "$status:$health" in
          running:healthy|running:starting|running:none) ok=1 ;;
          exited:*|created:*|dead:*) [ "$policy" = "no" ] && continue; ok=0 ;;
          *) ok=0 ;;
        esac
        echo "homelab_container_healthy{name=\"$name\"} $ok"
        echo "homelab_container_restarts{name=\"$name\"} $restarts"
      done
  fi
  echo "# HELP homelab_container_health_timestamp_seconds When the container health was last written."
  echo "# TYPE homelab_container_health_timestamp_seconds gauge"
  echo "homelab_container_health_timestamp_seconds $(date +%s)"
} >"$tmp"
chmod 644 "$tmp"
mv -f "$tmp" "$out"

# The host itself: boot, watchdog, failed units, disk (its own script; a
# failure there must not stop the heartbeat below).
TEXTFILE_DIR="$TEXTFILE_DIR" "$root/scripts/host-health.sh" || echo "host-health.sh failed" >&2

if [ -n "$HEARTBEAT_URL" ]; then
  if curl -fsS -m 5 -o /dev/null "$PROMETHEUS_HEALTH_URL" && curl -fsS -m 5 -o /dev/null "$GRAFANA_HEALTH_URL"; then
    curl -fsS -m 10 --retry 2 -o /dev/null "$HEARTBEAT_URL" || echo "heartbeat failed" >&2
  else
    echo "Prometheus or Grafana not healthy: no heartbeat this minute" >&2
  fi
fi
