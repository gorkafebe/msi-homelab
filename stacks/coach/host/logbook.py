"""homelab-log: log what the watch does not know.

    homelab-log rpe 7                 RPE of the latest activity waiting for one
    homelab-log rpe 7 <id>            RPE of a given activity
    homelab-log fuerza 45 5 [día]     another session: minutes, RPE; día = hoy (default), ayer or YYYY-MM-DD
                                      (fuerza / gimnasio, escalada, bici, natación, otro)
    homelab-log carrera 12 70 6 [día] [+400]
                                      a run the watch did not record: km, minutes, RPE, [day], [+climb m]
    homelab-log ver                   the last entries and the activities waiting for an RPE

Entries go to ~/training/log.jsonl (one JSON object per line), which the
agent reads. After an RPE the analysis of that activity starts at once in
the background (it no longer waits for the 15-minute timer).
"""
import datetime as dt
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402

SPORTS = {"fuerza": "strength", "gimnasio": "strength", "escalada": "climbing", "bici": "cycling",
          "natación": "swimming", "natacion": "swimming", "otro": "other"}
NAMES = {"strength": "fuerza", "climbing": "escalada", "cycling": "bici", "swimming": "natación",
         "other": "otra sesión", "running": "carrera"}


class Usage(Exception):
    pass


def _int(value, name, lo, hi):
    if not str(value).isdigit() or not lo <= int(value) <= hi:
        raise Usage(f"{name} debe ser un número entre {lo} y {hi}")
    return int(value)


def _day(value, today):
    if value in (None, "hoy"):
        return today
    if value == "ayer":
        return today - dt.timedelta(days=1)
    try:
        d = dt.date.fromisoformat(value)
    except ValueError:
        raise Usage("el día es hoy, ayer o AAAA-MM-DD") from None
    if d > today:
        raise Usage("ese día aún no ha llegado")
    return d


def waiting(state):
    """Activities waiting for an RPE, newest first."""
    acts = state.get("activities", {})
    return sorted(((aid, r) for aid, r in acts.items() if r.get("status") == "waiting"),
                  key=lambda x: (x[1].get("date", ""), x[0]), reverse=True)


def entry(argv, state, today, now):
    """Pure: the log entry for argv (raises Usage)."""
    if not argv:
        raise Usage(__doc__.split("\n\n")[1])
    cmd = argv[0]
    if cmd == "rpe" and len(argv) in (2, 3):
        rpe = _int(argv[1], "el RPE", 1, 10)
        if len(argv) == 3:
            if not argv[2].isdigit():
                raise Usage("el id de la actividad son cifras")
            aid = argv[2]
        else:
            w = waiting(state)
            if not w:
                raise Usage("no hay ninguna actividad esperando RPE; indica el id: homelab-log rpe N <id>")
            aid = w[0][0]
        return {"type": "rpe", "activity_id": aid, "rpe": rpe, "logged_at": now}
    if cmd == "carrera" and 4 <= len(argv) <= 6:
        try:
            km = float(argv[1].replace(",", "."))
        except ValueError:
            raise Usage("los km son un número, p. ej. 12 o 12,5") from None
        if not 0 < km <= 150:
            raise Usage("los km deben estar entre 0 y 150")
        minutes = _int(argv[2], "los minutos", 1, 1440)
        rpe = _int(argv[3], "el RPE", 1, 10)
        day, gain = None, None
        for extra in argv[4:]:
            if extra.startswith("+"):
                gain = _int(extra[1:], "el desnivel", 0, 10000)
            else:
                day = extra
        return {"type": "session", "sport": "running", "date": _day(day, today).isoformat(),
                "distance_km": round(km, 2), "elevation_gain_m": gain, "minutes": minutes, "rpe": rpe,
                "logged_at": now}
    if cmd in SPORTS and len(argv) in (3, 4):
        minutes = _int(argv[1], "los minutos", 1, 600)
        rpe = _int(argv[2], "el RPE", 1, 10)
        day = _day(argv[3] if len(argv) == 4 else None, today)
        return {"type": "session", "sport": SPORTS[cmd], "date": day.isoformat(), "minutes": minutes,
                "rpe": rpe, "logged_at": now}
    raise Usage(__doc__.split("\n\n")[1])


def describe(e, state):
    if e["type"] == "rpe":
        r = state.get("activities", {}).get(e["activity_id"])
        where = f" ({r.get('date')}, {r.get('sport')})" if r else ""
        return f"RPE {e['rpe']} para la actividad {e['activity_id']}{where}"
    extra = ""
    if e.get("distance_km"):
        extra = f"{e['distance_km']:g} km, " + (f"+{e['elevation_gain_m']} m, " if e.get("elevation_gain_m") else "")
    return f"{NAMES.get(e['sport'], e['sport'])} el {e['date']}: {extra}{e['minutes']} min, RPE {e['rpe']}"


def show(state):
    lines = []
    try:
        with open(C.MANUAL_LOG, encoding="utf-8") as f:
            last = [json.loads(x) for x in f if x.strip()][-10:]
    except FileNotFoundError:
        last = []
    lines.append("Últimas entradas:" if last else "Aún no hay entradas.")
    lines += ["  " + describe(e, state) for e in last]
    w = waiting(state)
    if w:
        lines.append("Esperando RPE:")
        lines += [f"  {aid}  {r.get('date')}  {r.get('sport')}" for aid, r in w]
    return "\n".join(lines)


def main(argv):
    C.ensure_dirs()
    state = C.load_json(C.STATE_FILE, {})
    if argv == ["ver"]:
        print(show(state))
        return 0
    now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        e = entry(argv, state, dt.date.today(), now)
    except Usage as u:
        print(u, file=sys.stderr)
        return 2
    old = os.umask(0o077)
    try:
        with open(C.MANUAL_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    finally:
        os.umask(old)
    print("Apuntado: " + describe(e, state))
    if e["type"] == "rpe":
        # Start the analysis now, detached; it takes the agent's lock itself.
        with open(os.path.join(C.TRAINING, "logs", "analyze.log"), "a", encoding="utf-8") as log:
            subprocess.Popen([os.path.join(C.COACH_DIR, "bin", "homelab-coach-analyze")],
                             stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        print("El análisis se prepara ahora; te llegará el aviso cuando esté listo.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
