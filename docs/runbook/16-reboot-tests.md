# 16 — Reboot, cold-boot and on-battery tests

**Status:** verified (2026-11-30), except test 4 over IPv6 (no IPv6 on the
mobile network used). Before the tests, a boot waited 2 minutes for the
unplugged cable; fixed on the way ([page 03](03-network-wifi.md#when-the-cable-is-unplugged)).

## Goal

Prove that the server comes back on its own, with its settings, after the
events a home server will meet.

## How to compare before and after

[`scripts/host-state.sh`](../../scripts/host-state.sh) prints, read-only and
without sudo, everything that must survive a reboot: failed units, the units
that matter (Docker, the battery limit, the backup timers), time zone, charge
thresholds, every container's state and health, the TCP ports listening
outside loopback, Grafana's health, every Prometheus target, Tailscale and
`tailscale serve`. A second part, not compared, records the boot itself: boot
time, how long after it each container started, battery and network state.

```sh
mkdir -p -m 700 ~/reboot-tests                     # outside the repository: it names local addresses
scripts/host-state.sh > ~/reboot-tests/before.txt
# ... the test ...
scripts/host-state.sh > ~/reboot-tests/after.txt
scripts/host-state.sh --diff ~/reboot-tests/before.txt ~/reboot-tests/after.txt   # SAME STATE
```

## Rules for every test

- One test at a time; keep the two state files of each.
- Keep physical access to the machine during the test.
- When working over SSH from an editor on the server itself, a reboot cuts the
  session: the state files are what carries over.

## Results

| # | Test | Expected | Result (2026-11-30) |
|---|---|---|---|
| 3 | Unplug the charger for 10 minutes | `Discharging`, the panel shows battery power; plugged again: `Not charging` | **pass**: 6–11 W drawn from the battery on the panel, 56 → 53 %; `Not charging` once plugged in (inside the 50–60 % band); state identical |
| 5 | From a device in the tailnet | `http://<hostname>:3000` opens Grafana's login; nothing else | **pass**: login page; Prometheus (`:9090`) does not answer |
| 4 | From another network (phone on mobile data, Wi-Fi off) | private ports do not answer | **pass over IPv4** (80, 443, 22, 3000: no answer). **IPv6 not verified**: the mobile network had no IPv6, and the server has a public IPv6 address — test it from a network that has one |
| 1 | Normal reboot (`sudo reboot`) | SSH back within minutes; same state | **pass**: back in 33 s; containers up 11 s after boot; only difference: no failed unit (the cable fix) |
| 2 | Cold boot: shut down, unplug, wait, plug in, power on | as test 1; charge limit still 50/60 | **pass**: off for 6.5 min without mains; 50/60 kept; same state, boot in 32 s |

Boot time before and after the cable fix: 2 min 27 s → 33 s (user space
2 min 4 s → 4 s); containers started 127 s → 11 s after boot.

Not covered: a fully drained battery and a BIOS update (the battery unit
rewrites the limit at every boot, so they should behave like test 2), and a
mains cut longer than the battery lasts.

If the server does not come back: go to it, open the lid, and read the end of
the previous boot's log with `journalctl -b -1 | tail -n 50`.

## Undo

Nothing to undo; delete `~/reboot-tests/` when done.
