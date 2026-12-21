#!/usr/bin/env python3
"""NVMe health as Prometheus metrics, from `smartctl --json` output.

    scripts/disk-health.py <file.json>      (run by scripts/host-health.sh)

Only homelab-disk-health.service runs smartctl, which needs root; this script
only reads the file it leaves. The serial number is never printed. A file that
cannot be used gives homelab_disk_smart_ok 0 (an alert), never a silent gap.
"""
import json
import os
import sys

FIELDS = (  # key in nvme_smart_health_information_log, metric, help, factor
    ("critical_warning", "critical_warning", "Critical warning bits of the drive; 0 is healthy.", 1),
    ("percentage_used", "wear_percent", "Rated endurance used, in percent (can pass 100).", 1),
    ("available_spare", "spare_percent", "Spare blocks left, in percent.", 1),
    ("available_spare_threshold", "spare_threshold_percent", "Spare level the drive considers too low.", 1),
    ("media_errors", "media_errors", "Unrecovered data integrity errors, lifetime.", 1),
    ("unsafe_shutdowns", "unsafe_shutdowns", "Power losses without a clean shutdown, lifetime.", 1),
    ("data_units_written", "written_bytes", "Bytes written, lifetime.", 512000),
    ("power_on_hours", "power_on_hours", "Hours powered on, lifetime.", 1),
)


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def metrics(path):
    out = []

    def gauge(name, text, value):
        name = "homelab_disk_" + name
        out.extend((f"# HELP {name} {text}", f"# TYPE {name} gauge", f"{name} {value}"))

    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        log = data["nvme_smart_health_information_log"]
        passed = data["smart_status"]["passed"] is True
        complete = all(number(log.get(k)) for k in ("critical_warning", "media_errors"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        log, passed, complete = {}, False, False
    gauge("smart_ok", "1 if the drive reports itself healthy, 0 if not or if it cannot be read.",
          int(passed and complete))
    for key, name, text, factor in FIELDS:
        if number(log.get(key)):
            gauge(name, text, log[key] * factor)
    try:
        gauge("read_timestamp_seconds", "When the drive was last read.", int(os.path.getmtime(path)))
    except OSError:
        pass
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: disk-health.py <file.json>")
    sys.stdout.write(metrics(sys.argv[1]))
