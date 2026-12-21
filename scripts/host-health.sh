#!/bin/sh
# Health of the host itself as Prometheus metrics, every minute. Run by
# scripts/container-health.sh (homelab-health.timer). Read-only, no sudo.
#
#   scripts/host-health.sh
#
# Protections are checked by their EFFECT, not by their files: on 2026-12-18
# the watchdog and the USB rule were installed, enabled and not working. Nor is
# a watchdog that is "active" enough: the chipset's (iTCO_wdt) was, and never
# reset this laptop (decision 0048), so only the one that was tested counts.
#
# Writes to the textfile folder:
#   boot.prom   homelab_previous_boot_clean      1 if the previous boot ended
#                 with a clean shutdown, 0 if it just stopped (a hang, a
#                 reset, a flat battery); absent without a previous boot
#               homelab_kernel_xhci_died         "HC died" lines in this boot
#   host.prom   homelab_watchdog_active          1 while a program (systemd)
#                 holds the software watchdog and a panic reboots, 0 if not
#               homelab_xhci_runtime_pm_off      1 if every USB controller is
#                 kept out of runtime suspend; absent without a controller
#               homelab_systemd_failed_units     how many units have failed
#               homelab_systemd_unit_failed{unit}  1 for each of them
#   disk.prom   see scripts/disk-health.py; only with its service installed
#               (runbook page 25)
#
# SYSFS, PROCFS, WATCHDOG_IDENTITY, SMART_JSON and TEXTFILE_DIR can be set for the tests.
set -eu

root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
TEXTFILE_DIR="${TEXTFILE_DIR:-$root/stacks/monitoring/textfile}"
SYSFS="${SYSFS:-/sys}"
PROCFS="${PROCFS:-/proc}"
WATCHDOG_IDENTITY="${WATCHDOG_IDENTITY:-Software Watchdog}"
SMART_JSON="${SMART_JSON:-/run/homelab-smart/disk.json}"

trap 'rm -f "$TEXTFILE_DIR"/.*.prom.tmp."$$"' EXIT

# stdin -> $TEXTFILE_DIR/<name>, atomically.
write_prom() {
  t="$TEXTFILE_DIR/.$1.tmp.$$"
  cat >"$t" && chmod 644 "$t" && mv -f "$t" "$TEXTFILE_DIR/$1"
}

# gauge <name> <help> <value>
gauge() { printf '# HELP %s %s\n# TYPE %s gauge\n%s %s\n' "$1" "$2" "$1" "$1" "$3"; }

# --- this boot and the previous one ------------------------------------------
# A clean shutdown always ends with journald's own "Journal stopped" line.
last=$(journalctl -b -1 -n 1 -q --no-pager -o cat 2>/dev/null || true)
died=$(journalctl -k -b -q --no-pager -o cat -g 'HC died' 2>/dev/null | wc -l)
{
  if [ -n "$last" ]; then
    clean=0; [ "$last" = "Journal stopped" ] && clean=1
    gauge homelab_previous_boot_clean "1 if the previous boot ended with a clean shutdown, 0 if it just stopped." "$clean"
  fi
  gauge homelab_kernel_xhci_died "Times the USB (xHCI) controller was declared dead in this boot." "$died"
} | write_prom boot.prom

# --- protections, by their effect; failed units --------------------------------
watchdog=0
for d in "$SYSFS"/class/watchdog/watchdog*; do
  [ "$(cat "$d/identity" 2>/dev/null)" = "$WATCHDOG_IDENTITY" ] || continue
  [ "$(cat "$d/state" 2>/dev/null)" = active ] && watchdog=1
done
# It ends in a panic, which only reboots if kernel.panic is above 0.
[ "$(cat "$PROCFS/sys/kernel/panic" 2>/dev/null || echo 0)" -gt 0 ] || watchdog=0

xhci=""
for d in "$SYSFS"/bus/pci/devices/*; do
  [ "$(cat "$d/class" 2>/dev/null)" = 0x0c0330 ] || continue
  if [ "$(cat "$d/power/control" 2>/dev/null)" = on ]; then xhci=${xhci:-1}; else xhci=0; fi
done

units=$(systemctl --failed --no-legend --plain | awk 'NF { print $1 }')
{
  gauge homelab_watchdog_active "1 while a program holds the software watchdog and a panic reboots, 0 if not." "$watchdog"
  [ -z "$xhci" ] || gauge homelab_xhci_runtime_pm_off "1 if every USB controller is kept out of runtime suspend." "$xhci"
  gauge homelab_systemd_failed_units "Number of systemd units in the failed state." "$(printf '%s' "$units" | grep -c . || true)"
  if [ -n "$units" ]; then
    echo "# HELP homelab_systemd_unit_failed 1 for each systemd unit in the failed state."
    echo "# TYPE homelab_systemd_unit_failed gauge"
    # Unit names may hold backslashes (\x2d): doubled in a label value.
    printf '%s\n' "$units" | sed 's/\\/\\\\/g; s/"/\\"/g; s/.*/homelab_systemd_unit_failed{unit="&"} 1/'
  fi
} | write_prom host.prom

# --- disk ----------------------------------------------------------------------
if [ -e "$SMART_JSON" ]; then
  python3 -I "$root/scripts/disk-health.py" "$SMART_JSON" | write_prom disk.prom
else
  rm -f "$TEXTFILE_DIR/disk.prom"
fi
