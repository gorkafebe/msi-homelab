"""homelab-coach-analyze: find new activities, wait for the RPE, analyse, notify.

Run by homelab-coach-analyze.timer every 15 minutes, or by hand:

    homelab-coach-analyze            one pass (what the timer does)
    homelab-coach-analyze <id>       analyse one activity now (no push)

State in ~/training/state.json. The first pass only records the activities
already there (no analysis, no push). An activity counts as new when it is
first seen within 7 days of its date; older ones (a bulk load of history)
are recorded and skipped. The analysis waits for the RPE logged with
homelab-log, at most 12 hours. Pushes (fixed texts) wait out 23:00-07:00.
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import energy  # noqa: E402

SCAN_DAYS = 14
NEW_WITHIN_DAYS = 7
RPE_WAIT_HOURS = 12
QUIET = (23, 7)          # no pushes from 23:00 to 07:00 (local)
MAX_ERRORS = 3

TEXTS = {   # fixed texts: never any figure or anything the model wrote
    "reminder": ("Entrenamiento", "Nueva actividad: apunta el RPE con homelab-log rpe N"),
    "ready": ("Entrenamiento", "Análisis listo: léelo por SSH en ~/training/analyses"),
}


def decide(state, scanned, now, today):
    """Pure. Returns (state, ids to analyse, number of new reminders)."""
    acts = state.setdefault("activities", {})
    first_pass = not state.get("initialized")
    to_analyse, reminders = [], 0
    for a in scanned:
        aid = str(a["id"])
        rec = acts.get(aid)
        if rec is None:
            age = (today - dt.date.fromisoformat(a["date"])).days
            status = "skipped" if first_pass or age > NEW_WITHIN_DAYS else "waiting"
            rec = acts[aid] = {"date": a["date"], "sport": a["sport"], "first_seen": now, "status": status}
            if status == "waiting" and a.get("rpe") is None:
                reminders += 1
        if rec["status"] == "waiting" and (a.get("rpe") is not None or now - rec["first_seen"] >= RPE_WAIT_HOURS * 3600):
            to_analyse.append(aid)
    state["initialized"] = True
    return state, to_analyse, reminders


def quiet(local_hour, quiet=QUIET):
    start, end = quiet
    return local_hour >= start or local_hour < end


def queue(state, kind, count=1):
    state.setdefault("outbox", []).append({"kind": kind, "count": count})


def flush(state, url, local_hour, send=None):
    """Send queued pushes unless in quiet hours; merge by kind. Returns sent kinds."""
    box = state.get("outbox", [])
    if not url:                      # pushes switched off: nothing to keep
        state["outbox"] = []
        return []
    if not box or quiet(local_hour):
        return []
    send = send or post
    kinds = []
    for kind in ("reminder", "ready"):
        n = sum(m["count"] for m in box if m["kind"] == kind)
        if n:
            title, text = TEXTS[kind]
            send(url, title, text if n == 1 else f"{text} ({n})")
            kinds.append(kind)
    state["outbox"] = []
    return kinds


def post(url, title, text):
    if not url.startswith("https://"):
        raise C.Failure("COACH_NTFY_URL must start with https://")
    req = urllib.request.Request(url, data=text.encode(), method="POST",
                                 headers={"Title": title, "Tags": "runner"})
    with urllib.request.urlopen(req, timeout=15) as r:
        r.read()


def analyse(conf, state, ids, notify=True):
    done = []
    token = energy.start()
    with C.Model(conf):
        for aid in ids:
            rec = state["activities"].setdefault(aid, {"status": "waiting", "first_seen": time.time()})
            try:
                out = C.agent(conf, "analyze", aid)
            except C.Failure as e:
                rec["errors"] = rec.get("errors", 0) + 1
                if rec["errors"] >= MAX_ERRORS:
                    rec["status"] = "failed"
                print(f"analysis of {aid} failed: {e}", file=sys.stderr)
                continue
            path = os.path.join(C.TRAINING, "analyses", f"{out['date']}-{aid}.md")
            C.write_private(path, out["markdown"])
            rec.update(status="done", file=os.path.basename(path), unverified=out["unsupported_numbers"])
            if notify:
                queue(state, "ready")
            done.append(path)
            print(f"analysis written: {path}")
    if done:
        energy.record(energy.stop("analysis", token, len(done)))
    return done


def main(argv):
    conf = C.read_conf()
    C.ensure_dirs()
    with C.Lock():
        state = C.load_json(C.STATE_FILE, {})
        if argv:
            if not argv[0].isdigit():
                print("usage: homelab-coach-analyze [activity id]", file=sys.stderr)
                return 2
            analyse(conf, state, [argv[0]], notify=False)
        else:
            scan = C.agent(conf, "scan", str(SCAN_DAYS))
            today = dt.datetime.now().date()
            state, ids, reminders = decide(state, scan["activities"], time.time(), today)
            if reminders:
                queue(state, "reminder", reminders)
            if ids:
                analyse(conf, state, ids)
        try:
            flush(state, conf.get("COACH_NTFY_URL"), dt.datetime.now().hour)
        except (OSError, C.Failure) as e:      # keep the outbox; next pass retries
            print(f"push not sent: {e}", file=sys.stderr)
        C.write_private(C.STATE_FILE, json.dumps(state, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except C.Failure as e:
        print(f"homelab-coach-analyze: {e}", file=sys.stderr)
        sys.exit(1)
