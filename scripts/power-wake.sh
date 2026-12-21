#!/bin/sh
# Wake by itself after a power cut (decision 0043, runbook page 23). Run as
# root by host/systemd/homelab-power-wake.service.
#
#   scripts/power-wake.sh guard   at boot, before Docker
#   scripts/power-wake.sh arm     at shutdown, after Docker has stopped
#
# The laptop's firmware has no "power on with AC" option, so after the clean
# power-off at 10 % it would stay off when the power comes back. Instead:
#
#   arm    powering off on battery at or below ARM_PCT: set the RTC alarm to
#          wake the machine in WAKE_MIN minutes. Otherwise clear the alarm
#          (a manual power-off with charge left, or on mains, stays off).
#   guard  booting with the charger out and the charge at or below ARM_PCT
#          (the cut goes on): set the alarm again and power off at once,
#          before Docker and the heartbeat start. With mains: clear the
#          alarm and let the boot go on.
#
# Every check fails open: no AC or battery reading means a normal boot.
# PS and ALARM can be set for the tests (scripts/test-host-scripts.sh).
set -eu

WAKE_MIN=${WAKE_MIN:-5}
ARM_PCT=${ARM_PCT:-15}
PS=${PS:-/sys/class/power_supply}
ALARM=${ALARM:-/sys/class/rtc/rtc0/wakealarm}

log() { echo "power-wake: $*"; }

# 1 if a mains supply is online, 0 if not, empty if unknown.
ac_online() {
  for d in "$PS"/*; do
    [ "$(cat "$d/type" 2>/dev/null)" = Mains ] || continue
    cat "$d/online" 2>/dev/null && return 0
  done
}

# Charge in percent of the first battery, empty if unknown.
capacity() {
  for d in "$PS"/*; do
    [ "$(cat "$d/type" 2>/dev/null)" = Battery ] || continue
    cat "$d/capacity" 2>/dev/null && return 0
  done
}

set_alarm() {
  echo 0 > "$ALARM"
  echo "+$((WAKE_MIN * 60))" > "$ALARM"
  log "RTC alarm in $WAKE_MIN min ($(cat "$ALARM"), epoch)"
}

clear_alarm() { echo 0 > "$ALARM" 2>/dev/null || true; }

# 0 when on battery at or below ARM_PCT (both readings known).
low_on_battery() {
  ac=$(ac_online); cap=$(capacity)
  [ "$ac" = 0 ] && [ -n "$cap" ] && [ "$cap" -le "$ARM_PCT" ]
}

# Both come from the unit's environment: whole numbers only.
case $WAKE_MIN in ''|*[!0-9]*) log "WAKE_MIN not a number"; exit 1 ;; esac
case $ARM_PCT in ''|*[!0-9]*) log "ARM_PCT not a number"; exit 1 ;; esac

case ${1:-} in
  arm)
    if low_on_battery; then
      log "powering off on battery at $cap %"
      set_alarm
    else
      clear_alarm
      log "no wake alarm (mains: ${ac:-?}, charge: ${cap:-?} %)"
    fi
    ;;
  guard)
    if low_on_battery; then
      log "woke on battery at $cap %: the cut goes on, powering off again"
      set_alarm
      systemctl --no-block poweroff
    else
      clear_alarm
      log "boot goes on (mains: ${ac:-?}, charge: ${cap:-?} %)"
    fi
    ;;
  *)
    echo "usage: $0 guard|arm" >&2
    exit 2
    ;;
esac
