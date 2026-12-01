"""Energy of the training agent's jobs, from the CPU package counter (RAPL)
that Prometheus already scrapes. Standard library only; loopback only.

    energy.py start                       print a start token (time and idle power)
    energy.py stop <kind> <token> [n]     record one job of <kind> (ask, analysis, plan), n jobs in it
    energy.py report [YYYY-MM]            the month's jobs, kWh and cost (default: this month)

How a job is measured, without making it wait: the counter's samples just
before the start and just before the end (Prometheus scrapes every 15 s, so
the window can be shifted by up to 15 s at each end) give the average
package power over the job; minus the idle power (the lowest 1-minute
package power in the 6 hours before the job), times the job's real
duration, is the energy the model added. Jobs shorter than one scrape
interval may get no window and no figure. Cost with the electricity price at the end of the job, when the
panel has it. A missing Prometheus or counter only leaves the figures empty.

Written: one JSON line per job in ~/training/logs/energy.jsonl (private, it
tells when jobs ran) and generic counters per kind in the panel's textfile
folder (coach.prom): jobs, seconds, joules, euros — no health data.
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.parse
import urllib.request

PROM = os.environ.get("COACH_PROM_URL", "http://127.0.0.1:9090")
COUNTER = 'node_rapl_joules_total{rapl_zone="package"}'
PRICE = "msi_electricity_price_eur_per_kwh"
# Idle = the lowest 1-minute package power of the last 6 hours: with jobs one
# after another, a shorter window never sees a quiet minute.
IDLE = 'min_over_time(rate(node_rapl_joules_total{rapl_zone="package"}[1m])[6h:1m])'
HOME = os.path.expanduser("~")
TRAINING = os.environ.get("COACH_TRAINING_DIR", os.path.join(HOME, "training"))
LOG = os.environ.get("COACH_ENERGY_LOG", os.path.join(TRAINING, "logs", "energy.jsonl"))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TEXTFILE_DIR = os.environ.get("TEXTFILE_HOST_DIR", os.path.join(REPO, "stacks", "monitoring", "textfile"))
PROM_FILE = "coach.prom"
KINDS = ("ask", "analysis", "plan")


def _query(expr, at=None):
    """Value of an instant query, or None (Prometheus down, no data)."""
    params = {"query": expr}
    if at is not None:
        params["time"] = f"{at:.3f}"
    url = f"{PROM}/api/v1/query?" + urllib.parse.urlencode(params)
    if not url.startswith(("http://127.0.0.1", "http://localhost")):
        return None                                     # loopback only
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            res = json.load(r)["data"]["result"]
        return float(res[0]["value"][1]) if res else None
    except (OSError, ValueError, KeyError, IndexError):
        return None


def sample(at):
    """(sample time, joules) of the package counter's last sample before `at`."""
    t = _query(f"timestamp({COUNTER})", at)
    j = _query(COUNTER, at)
    return (t, j) if t is not None and j is not None else None


def start(now=None):
    now = time.time() if now is None else now
    return {"t": now, "idle_w": _query(IDLE, now), "s": sample(now)}


def compute(begin, end, idle_w, job_seconds):
    """Pure: (window seconds, average package W, joules added above idle) or Nones."""
    if not begin or not end:
        return None, None, None
    secs = end[0] - begin[0]
    joules = end[1] - begin[1]
    if secs <= 0 or joules < 0:                         # no new sample, or the counter wrapped
        return None, None, None
    avg_w = joules / secs
    added = (avg_w - (idle_w or 0)) * job_seconds
    return round(secs, 1), round(avg_w, 2), round(max(added, 0.0), 1)


def stop(kind, token, n=1, now=None):
    now = time.time() if now is None else now
    end = sample(now)
    secs, avg_w, added = compute(token.get("s"), end, token.get("idle_w"), now - token["t"])
    price = _query(PRICE, now)
    rec = {"ts": round(now), "kind": kind, "jobs": n, "seconds": round(now - token["t"], 1),
           "window_s": secs, "avg_package_w": avg_w, "added_j": added,
           "idle_w": round(token["idle_w"], 2) if token.get("idle_w") is not None else None,
           "price_eur_kwh": price,
           "cost_eur": round(added / 3.6e6 * price, 5) if added is not None and price is not None else None}
    return rec


def counters_text(old, rec):
    """Pure: the coach.prom text after adding `rec` to the counters in `old`
    ({(metric, kind): value})."""
    c = dict(old)

    def add(metric, value):
        if value is not None:
            c[(metric, rec["kind"])] = c.get((metric, rec["kind"]), 0.0) + value
    add("homelab_coach_jobs_total", rec["jobs"])
    add("homelab_coach_job_seconds_total", rec["seconds"])
    add("homelab_coach_energy_joules_total", rec["added_j"])
    add("homelab_coach_cost_eur_total", rec["cost_eur"])
    c[("homelab_coach_last_job_timestamp_seconds", rec["kind"])] = rec["ts"]
    helps = {
        "homelab_coach_jobs_total": ("counter", "Training-agent jobs run, by kind."),
        "homelab_coach_job_seconds_total": ("counter", "Seconds spent in training-agent jobs, by kind."),
        "homelab_coach_energy_joules_total": ("counter", "CPU package energy the agent's model added above idle, by kind (RAPL, approximate)."),
        "homelab_coach_cost_eur_total": ("counter", "Electricity cost of that energy at the price of the moment, by kind."),
        "homelab_coach_last_job_timestamp_seconds": ("gauge", "When the last job of each kind ended."),
    }
    lines = []
    for metric, (typ, help_) in helps.items():
        rows = sorted((k, v) for (m, k), v in c.items() if m == metric)
        if not rows:
            continue
        lines += [f"# HELP {metric} {help_}", f"# TYPE {metric} {typ}"]
        lines += [f'{metric}{{kind="{k}"}} {round(v, 5):g}' for k, v in rows]
    return "\n".join(lines) + "\n"


def read_counters(path):
    out = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.startswith("homelab_coach_") and '{kind="' in line:
                    name, rest = line.split("{", 1)
                    kind = rest.split('"')[1]
                    out[(name, kind)] = float(line.rsplit(" ", 1)[1])
    except (FileNotFoundError, ValueError):
        pass
    return out


def record(rec):
    old = os.umask(0o077)
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
    finally:
        os.umask(old)
    if os.environ.get("COACH_ENERGY_TEXTFILE", "1") != "1" or not os.path.isdir(TEXTFILE_DIR):
        return
    path = os.path.join(TEXTFILE_DIR, PROM_FILE)
    tmp = os.path.join(TEXTFILE_DIR, f".{PROM_FILE}.tmp.{os.getpid()}")   # not *.prom: never read half-written
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(counters_text(read_counters(path), rec))
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def summary(records, month):
    """Pure: totals of a month (YYYY-MM) by kind."""
    out = {}
    for r in records:
        if dt.datetime.fromtimestamp(r["ts"]).strftime("%Y-%m") != month:
            continue
        k = out.setdefault(r["kind"], {"jobs": 0, "seconds": 0.0, "added_wh": 0.0, "cost_eur": 0.0,
                                       "measured": 0})
        k["jobs"] += r.get("jobs", 1)
        k["seconds"] += r["seconds"]
        if r.get("added_j") is not None:
            k["added_wh"] += r["added_j"] / 3600
            k["measured"] += 1
        if r.get("cost_eur") is not None:
            k["cost_eur"] += r["cost_eur"]
    return out


def report(month):
    try:
        with open(LOG, encoding="utf-8") as f:
            records = [json.loads(x) for x in f if x.strip()]
    except FileNotFoundError:
        records = []
    s = summary(records, month)
    if not s:
        return f"Sin trabajos del agente en {month}."
    names = {"ask": "preguntas", "analysis": "análisis", "plan": "planes"}
    lines = [f"Agente en {month} (energía añadida por el modelo, sobre el reposo):"]
    tot_wh = tot_eur = 0.0
    for kind in sorted(s):
        k = s[kind]
        per = k["added_wh"] / k["measured"] if k["measured"] else None
        lines.append(f"  {names.get(kind, kind):10s} {k['jobs']:4d} trabajos · {k['seconds'] / 60:6.1f} min · "
                     f"{k['added_wh']:7.2f} Wh" + (f" ({per:.2f} Wh/trabajo)" if per is not None else "")
                     + f" · {k['cost_eur']:.4f} €")
        tot_wh += k["added_wh"]
        tot_eur += k["cost_eur"]
    lines.append(f"  total: {tot_wh / 1000:.4f} kWh · {tot_eur:.4f} €")
    return "\n".join(lines)


def main(argv):
    if argv[:1] == ["start"]:
        print(json.dumps(start()))
        return 0
    if argv[:1] == ["stop"] and len(argv) in (3, 4) and argv[1] in KINDS:
        try:
            token = json.loads(argv[2])
        except ValueError:
            return 0                                    # never fail a job over its measurement
        record(stop(argv[1], token, int(argv[3]) if len(argv) == 4 else 1))
        return 0
    if argv[:1] == ["report"]:
        print(report(argv[1] if len(argv) > 1 else dt.date.today().strftime("%Y-%m")))
        return 0
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
