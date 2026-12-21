#!/bin/sh
# Offline tests of the scripts that watch and protect the host (run by
# `make test` and CI): host-health.sh, disk-health.py, container-health.sh's
# heartbeat and power-wake.sh.
#
# Everything the scripts call is replaced: fake sysfs folders, and stand-ins
# for systemctl, journalctl, docker and curl first in PATH. Nothing on the
# machine is read, powered off or pinged.
set -eu

root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT INT TERM
fails=0

# has|hasnt <description> <file> <exact line>
has() { if grep -q -x -F -e "$3" "$2"; then echo "PASS $1"; else echo "FAIL $1: no line '$3'"; fails=$((fails + 1)); fi; }
hasnt() { if grep -q -F -e "$3" "$2"; then echo "FAIL $1: found '$3'"; fails=$((fails + 1)); else echo "PASS $1"; fi; }

# --- stand-ins -----------------------------------------------------------------
bin="$work/bin"; mkdir "$bin" "$work/home"
export PATH="$bin:$PATH" HOME="$work/home" CALLS="$work/calls" STUB="$work/stub"
mkdir "$STUB"
cat >"$bin/journalctl" <<'S'
#!/bin/sh
case "$*" in *"-b -1"*) cat "$STUB/last" ;; *"HC died"*) cat "$STUB/died" ;; esac
S
cat >"$bin/systemctl" <<'S'
#!/bin/sh
case "$*" in *--failed*) cat "$STUB/failed" ;; *) echo "systemctl $*" >>"$CALLS" ;; esac
S
cat >"$bin/docker" <<'S'
#!/bin/sh
exit 0
S
cat >"$bin/curl" <<'S'
#!/bin/sh
for u; do :; done
echo "curl $u" >>"$CALLS"
[ ! -e "$STUB/down" ] || ! grep -q -x -F -e "$u" "$STUB/down"
S
chmod +x "$bin"/*

# --- host-health.sh --------------------------------------------------------------
sys="$work/sys"; tf="$work/tf"
mkdir -p "$tf" "$sys/class/watchdog/watchdog0" "$sys/bus/pci/devices/usb/power" "$sys/bus/pci/devices/other/power"
echo 0x0c0330 >"$sys/bus/pci/devices/usb/class"; echo 0x030000 >"$sys/bus/pci/devices/other/class"
echo auto >"$sys/bus/pci/devices/other/power/control"
proc="$work/proc"; mkdir -p "$proc/sys/kernel"; echo 10 >"$proc/sys/kernel/panic"
health() { SYSFS="$sys" PROCFS="$proc" TEXTFILE_DIR="$tf" SMART_JSON="$work/smart.json" "$root/scripts/host-health.sh"; }

echo "Journal stopped" >"$STUB/last"; : >"$STUB/died"; : >"$STUB/failed"
echo "Software Watchdog" >"$sys/class/watchdog/watchdog0/identity"
echo active >"$sys/class/watchdog/watchdog0/state"; echo on >"$sys/bus/pci/devices/usb/power/control"
health
has "healthy: clean boot" "$tf/boot.prom" "homelab_previous_boot_clean 1"
has "healthy: no USB death" "$tf/boot.prom" "homelab_kernel_xhci_died 0"
has "healthy: watchdog held" "$tf/host.prom" "homelab_watchdog_active 1"
has "healthy: USB power management off" "$tf/host.prom" "homelab_xhci_runtime_pm_off 1"
has "healthy: no failed unit" "$tf/host.prom" "homelab_systemd_failed_units 0"
if [ -e "$tf/disk.prom" ]; then echo "FAIL disk.prom exists"; fails=$((fails + 1)); else echo "PASS no disk metrics without the service"; fi

echo 0 >"$proc/sys/kernel/panic"; health
has "a panic would not reboot: watchdog does not count" "$tf/host.prom" "homelab_watchdog_active 0"
echo 10 >"$proc/sys/kernel/panic"; echo inactive >"$sys/class/watchdog/watchdog0/state"; health
has "nobody holds the watchdog" "$tf/host.prom" "homelab_watchdog_active 0"
echo active >"$sys/class/watchdog/watchdog0/state"; echo iTCO_wdt >"$sys/class/watchdog/watchdog0/identity"; health
has "the chipset's watchdog does not count" "$tf/host.prom" "homelab_watchdog_active 0"

echo "some last line" >"$STUB/last"; echo "HC died; cleaning up" >"$STUB/died"
printf '%s\n' 'a.service loaded failed failed A' 'dev-x\x2dy.mount loaded failed failed B' >"$STUB/failed"
rm -r "$sys/class/watchdog/watchdog0"; echo auto >"$sys/bus/pci/devices/usb/power/control"
health
has "broken: unclean boot" "$tf/boot.prom" "homelab_previous_boot_clean 0"
has "broken: USB death counted" "$tf/boot.prom" "homelab_kernel_xhci_died 1"
has "broken: no watchdog device" "$tf/host.prom" "homelab_watchdog_active 0"
has "broken: USB power management on" "$tf/host.prom" "homelab_xhci_runtime_pm_off 0"
has "broken: failed units counted" "$tf/host.prom" "homelab_systemd_failed_units 2"
has "broken: unit name escaped" "$tf/host.prom" 'homelab_systemd_unit_failed{unit="dev-x\\x2dy.mount"} 1'
: >"$STUB/last"; health
hasnt "no previous boot: metric absent" "$tf/boot.prom" "homelab_previous_boot_clean"

# --- disk-health.py ----------------------------------------------------------------
smart() { printf '%s' "$1" >"$work/smart.json"; health; }
smart '{"serial_number":"SECRET","smart_status":{"passed":true},"nvme_smart_health_information_log":{"critical_warning":0,"percentage_used":3,"available_spare":100,"available_spare_threshold":10,"media_errors":0,"data_units_written":2}}'
has "disk: healthy" "$tf/disk.prom" "homelab_disk_smart_ok 1"
has "disk: wear" "$tf/disk.prom" "homelab_disk_wear_percent 3"
has "disk: units to bytes" "$tf/disk.prom" "homelab_disk_written_bytes 1024000"
hasnt "disk: no serial number" "$tf/disk.prom" "SECRET"
smart '{"smart_status":{"passed":false},"nvme_smart_health_information_log":{"critical_warning":4,"media_errors":7}}'
has "disk: failing" "$tf/disk.prom" "homelab_disk_smart_ok 0"
has "disk: errors" "$tf/disk.prom" "homelab_disk_media_errors 7"
for bad in '' '[]' '{"smart_status":{"passed":true}}' '{"smart_status":{"passed":true},"nvme_smart_health_information_log":{}}'; do
  smart "$bad"; has "disk: unusable file '$bad' is not healthy" "$tf/disk.prom" "homelab_disk_smart_ok 0"
done

# --- the heartbeat of container-health.sh --------------------------------------------
mkdir -p "$HOME/.config/homelab"
echo 'HEARTBEAT_URL="http://ping.invalid/x"' >"$HOME/.config/homelab/health.conf"
beat() { : >"$CALLS"; SYSFS="$sys" PROCFS="$proc" TEXTFILE_DIR="$tf" SMART_JSON=/nonexistent "$root/scripts/container-health.sh" 2>/dev/null; }
beat; has "heartbeat: sent when healthy" "$CALLS" "curl http://ping.invalid/x"
for u in http://127.0.0.1:9090/-/healthy http://127.0.0.1:3000/api/health; do
  echo "$u" >"$STUB/down"; beat; hasnt "heartbeat: silent when $u fails" "$CALLS" "ping.invalid"
done
rm "$STUB/down"
sed 's/^set -eu$/exit 1/' "$root/scripts/host-health.sh" >"$work/broken.sh"
mkdir -p "$work/copy/scripts"; cp "$root/scripts/container-health.sh" "$work/copy/scripts/"
cp "$work/broken.sh" "$work/copy/scripts/host-health.sh"; chmod +x "$work/copy/scripts/host-health.sh"
: >"$CALLS"; TEXTFILE_DIR="$tf" "$work/copy/scripts/container-health.sh" 2>/dev/null
has "heartbeat: sent even if host-health.sh breaks" "$CALLS" "curl http://ping.invalid/x"

# --- power-wake.sh ---------------------------------------------------------------------
ps="$work/ps"; mkdir -p "$ps/ac" "$ps/bat"; echo Mains >"$ps/ac/type"; echo Battery >"$ps/bat/type"
# wake <arm|guard> <mains 0/1/-> <charge/-> ; leaves the alarm in $work/alarm
wake() {
  : >"$CALLS"; echo old >"$work/alarm"; rm -f "$ps/ac/online" "$ps/bat/capacity"
  [ "$2" = - ] || echo "$2" >"$ps/ac/online"
  [ "$3" = - ] || echo "$3" >"$ps/bat/capacity"
  PS="$ps" ALARM="$work/alarm" WAKE_MIN=5 ARM_PCT=15 "$root/scripts/power-wake.sh" "$1" >/dev/null
}
off="systemctl --no-block poweroff"
wake arm 0 10; has "arm: low battery sets the alarm" "$work/alarm" "+300"
wake arm 0 16; has "arm: charge left clears it" "$work/alarm" "0"
wake arm 1 10; has "arm: on mains clears it" "$work/alarm" "0"
wake guard 0 15; has "guard: cut goes on, alarm" "$work/alarm" "+300"; has "guard: cut goes on, power off" "$CALLS" "$off"
wake guard 1 5; has "guard: mains back clears the alarm" "$work/alarm" "0"; hasnt "guard: mains back boots" "$CALLS" "poweroff"
wake guard - 5; hasnt "guard: unknown mains boots" "$CALLS" "poweroff"
wake guard 0 -; hasnt "guard: unknown charge boots" "$CALLS" "poweroff"

if [ "$fails" -ne 0 ]; then echo "HOST SCRIPT TESTS FAILED ($fails)"; exit 1; fi
echo "HOST SCRIPT TESTS OK"
