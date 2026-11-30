#!/bin/sh
# Read-only snapshot of what must survive a reboot (runbook page 16).
#
#   scripts/host-state.sh                 > ~/reboot-tests/<name>.txt
#   scripts/host-state.sh --diff <before> <after>
#
# Prints "key: value" lines that should be IDENTICAL before and after a
# reboot, then, after the line "## this boot", facts that change with every
# boot (boot id, timings). --diff compares only the first part. Needs no sudo
# and changes nothing. The output names local addresses and the tailnet: keep
# it out of the repository.
set -u

if [ "${1:-}" = "--diff" ]; then
  [ $# -eq 3 ] || { echo "usage: $0 --diff <before> <after>" >&2; exit 2; }
  a=$(mktemp); b=$(mktemp)
  sed -e '/^## this boot/,$d' -e '/^# host-state /d' "$2" >"$a"
  sed -e '/^## this boot/,$d' -e '/^# host-state /d' "$3" >"$b"
  if diff -u "$a" "$b"; then echo "SAME STATE"; rc=0; else rc=1; fi
  rm -f "$a" "$b"; exit "$rc"
fi

root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
bat=/sys/class/power_supply/BAT1

echo "# host-state $(date -u +%FT%TZ)"
echo "failed units: $(systemctl --failed --no-legend --plain | awk '{print $1}' | sort | tr '\n' ' ')"
for u in docker.service battery-charge-limit.service homelab-backup.timer homelab-restore-test.timer; do
  echo "unit $u: $(systemctl is-enabled "$u" 2>/dev/null) $(systemctl is-active "$u" 2>/dev/null)"
done
echo "time zone: $(timedatectl show -p Timezone --value)"
echo "charge thresholds: $(cat $bat/charge_control_start_threshold 2>/dev/null)/$(cat $bat/charge_control_end_threshold 2>/dev/null)"

# Containers: name and health only (uptimes differ by definition).
docker ps -a --format '{{.Names}}' | sort | while read -r c; do
  echo "container $c: $(docker inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}} restarts={{.RestartCount}}' "$c")"
done

# Listening TCP ports outside loopback: address (or interface) and port.
ss -tlnH | awk '{print $4}' | grep -v -E '^(127\.|\[::1\]|\[::ffff:127\.)' \
  | sed -E 's/^.*%([a-z0-9]+):([0-9]+)$/\1:\2/' | sort -u | sed 's/^/listen /'

# The monitoring stack answers and every Prometheus target is up.
echo "grafana: $(curl -s -m 5 http://127.0.0.1:3000/api/health | tr -d ' \n' | sed 's/.*"database":"\([a-z]*\)".*/database=\1/')"
curl -s -m 5 'http://127.0.0.1:9090/api/v1/targets?state=active' \
  | python3 -I -c 'import json,sys
for t in sorted(json.load(sys.stdin)["data"]["activeTargets"], key=lambda t: (t["labels"]["job"], t["labels"]["instance"])):
    print("target", t["labels"]["job"], t["labels"]["instance"] + ":", t["health"])' 2>/dev/null \
  || echo "targets: Prometheus not answering"

echo "tailscale: $(tailscale status --self --peers=false >/dev/null 2>&1 && echo up || echo down)"
tailscale serve status 2>/dev/null | grep -E '^(https?|tcp)://' | sed 's/^/serve /'
[ -f "$root/stacks/monitoring/textfile/backup.prom" ] \
  && echo "backup metrics: present" || echo "backup metrics: missing"

echo "## this boot (not compared)"
echo "boot id: $(cat /proc/sys/kernel/random/boot_id)"
echo "booted at: $(uptime -s)"
echo "now: $(date '+%F %T')"
echo "systemd: $(systemd-analyze 2>/dev/null | head -1)"
echo "wait-online: $(systemctl show -p ActiveState --value systemd-networkd-wait-online.service)"
echo "ac online: $(cat /sys/class/power_supply/ADP1/online 2>/dev/null)"
echo "battery: $(cat $bat/status 2>/dev/null) $(cat $bat/capacity 2>/dev/null)%"
echo "gpu runtime: $(cat /sys/bus/pci/devices/0000:01:00.0/power/runtime_status 2>/dev/null)"
echo "network: $(networkctl list --no-legend 2>/dev/null | awk '$2 != "lo" && $2 !~ /^(br-|veth|docker)/ {printf "%s=%s ", $2, $4}')"
boot=$(date -d "$(uptime -s)" +%s)
docker ps --format '{{.Names}}' | sort | while read -r c; do
  s=$(date -d "$(docker inspect -f '{{.State.StartedAt}}' "$c")" +%s)
  echo "started $c: +$((s - boot)) s after boot"
done
