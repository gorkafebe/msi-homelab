#!/bin/sh
# Loads the provisioned alert rules and the server dashboard in a throwaway
# Grafana without network (run by `make grafana-test` and CI), and checks that
# every one is there. A rule Grafana rejects stops it from starting at all:
# better here than on the real panel.
set -eu

root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
g="$root/stacks/monitoring/grafana"
image=$(awk '$1 == "image:" && $2 ~ /^grafana\/grafana:/ { print $2; exit }' "$root/stacks/monitoring/compose.yaml")
name="homelab-grafana-test-$$"
trap 'docker rm -f "$name" >/dev/null 2>&1 || true' EXIT INT TERM

docker run -d --name "$name" --network none \
  -e GF_SECURITY_ADMIN_PASSWORD=test-only -e GF_PLUGINS_PREINSTALL_DISABLED=true \
  -v "$g/provisioning/datasources/prometheus.yaml:/etc/grafana/provisioning/datasources/prometheus.yaml:ro" \
  -v "$g/provisioning/dashboards/server.yaml:/etc/grafana/provisioning/dashboards/server.yaml:ro" \
  -v "$g/dashboards:/etc/grafana/dashboards:ro" \
  -v "$g/provisioning/alerting/rules.yaml:/etc/grafana/provisioning/alerting/rules.yaml:ro" \
  -v "$g/provisioning/alerting/contact-none.yaml:/etc/grafana/provisioning/alerting/contact.yaml:ro" \
  "$image" >/dev/null

api() {
  docker exec "$name" wget -qO- --header "Authorization: Basic $(printf admin:test-only | base64)" \
    "http://127.0.0.1:3000$1" 2>/dev/null
}
i=0
until api /api/health >/dev/null; do
  i=$((i + 1))
  if [ "$i" -gt 90 ] || [ "$(docker inspect -f '{{.State.Running}}' "$name")" != true ]; then
    echo "Grafana did not start:" >&2
    docker logs "$name" 2>&1 | grep -iE 'level=error|^Error|failure' | tail -n 5 >&2
    exit 1
  fi
  sleep 1
done

want=$(grep -c '^      - uid: ' "$g/provisioning/alerting/rules.yaml")
got=$(api /api/v1/provisioning/alert-rules | grep -o '"ruleGroup":' | wc -l)
[ "$got" -eq "$want" ] || { echo "alert rules: $got loaded, $want in the file" >&2; exit 1; }
# The dashboards appear a moment after the server answers.
i=0
until api '/api/search?type=dash-db' | grep -q '"uid"'; do
  i=$((i + 1)); [ "$i" -le 30 ] || { echo "the server dashboard did not load" >&2; exit 1; }
  sleep 1
done
echo "GRAFANA TEST OK ($got alert rules, dashboard loaded)"
