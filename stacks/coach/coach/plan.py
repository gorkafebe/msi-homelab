"""The weekly plan: built by the code, checked by the code.

`build()` turns the athlete's profile, the previous plans and the real data
into a 7-day plan with every figure (phase, km, climb, minutes, zones,
intervals, gym). `validate()` checks a plan against the rules the athlete
chose and is run on every plan before it is written; the model only adds
explanations (coach.cli) and never changes a figure.

The shape of the week comes from the private profile ([week] in
athlete.toml): one role per day, Monday to Sunday —
  rest      no session at all
  quality1  the first hard run (uphill intervals, long climbs)
  quality2  the second hard run (threshold, tempo)
  easy      an easy run (the one before the long run carries downhill technique)
  long      the long run
  other     another sport, fixed (title in `other_title`); never hard
plus, optionally, `extra_easy_day` (an easy 30-40 min run on an "other" day
from the build phase on) and `gym_day` (a quality day). Without a profile
week, DEFAULT_WEEK is used.

Rules (checked by validate() whatever the shape):
- the rest days have no session; the "other" days keep their sport and no
  hard run;
- weekly running km grows by at most max(10 %, 5 km); every 4th week is a
  deload (-25 %); the last two weeks taper;
- at most 2 hard days, never consecutive, never the day before the long run;
- gym only on a quality day;
- long run: at most +15 min on the previous one and 40 % of the running time;
- a signal (resting heart rate, load jump) gives a cautious week, unless a
  normal one is asked for.
"""
import datetime as dt

DAYS_ES = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
DAY_KEYS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
ROLES = ("rest", "quality1", "quality2", "easy", "long", "other")
DEFAULT_WEEK = {"days": ["rest", "quality1", "easy", "quality2", "easy", "easy", "long"],
                "gym_day": "martes", "other_title": "Otro deporte"}
ROLE_SHARE = {"quality1": .20, "quality2": .20, "long": .35, "easy": .25}     # easy: split among easy days
PHASE_ES = {"base": "base", "build": "construcción", "specific": "específica", "taper": "afinamiento"}
CAP_KM = {"base": 40, "build": 50, "specific": 60, "taper": 60}
CLIMB_PER_KM = {"base": 20, "build": 30, "specific": 40, "taper": 30}     # m of climb per km
CLIMB_SHARE = {"quality1": .20, "quality2": .15, "easy": .10, "long": .55}   # easy: split
EXTRA_EASY_KM = 5.5
DELOAD = 0.75
TAPER = {1: 0.65, 0: 0.40}         # weeks to race -> share of the peak
LONG_STEP_MIN = 15
LONG_MAX_SHARE = 0.40


def week_shape(profile):
    """The validated week shape: roles by day index, gym and extra-run days."""
    w = dict(DEFAULT_WEEK, **(profile.get("week") or {}))
    days = list(w["days"])
    if len(days) != 7 or any(r not in ROLES for r in days):
        raise ValueError("week.days must list 7 roles among " + ", ".join(ROLES))
    for r in ("quality1", "quality2", "long"):
        if days.count(r) != 1:
            raise ValueError(f"week.days needs exactly one {r}")
    q = sorted(days.index(r) for r in ("quality1", "quality2"))
    long_i = days.index("long")
    if q[1] - q[0] == 1 or (long_i - 1) % 7 in q:
        raise ValueError("the quality days cannot be consecutive nor the day before the long run")

    def idx(name):
        if not name:
            return None
        if name not in DAY_KEYS:
            raise ValueError(f"unknown day {name!r}")
        return DAY_KEYS.index(name)
    gym, extra = idx(w.get("gym_day")), idx(w.get("extra_easy_day"))
    if gym is not None and days[gym] not in ("quality1", "quality2"):
        raise ValueError("gym_day must be a quality day")
    if extra is not None and days[extra] != "other":
        raise ValueError("extra_easy_day must be an 'other' day")
    return {"days": days, "gym": gym, "extra": extra, "other_title": w.get("other_title", "Otro deporte")}


def monday_of(day):
    return day - dt.timedelta(days=day.weekday())


def phase_of(monday, race_date):
    """('base'|'build'|'specific'|'taper', weeks to race week, week n in phase, weeks in phase)."""
    wtr = (monday_of(race_date) - monday).days // 7
    if wtr <= 1:
        return "taper", wtr, 2 - wtr, 2
    if wtr <= 8:
        return "specific", wtr, 9 - wtr, 7
    if wtr <= 13:
        return "build", wtr, 14 - wtr, 5
    return "base", wtr, None, None


def run_minutes(km, climb_m, kind="easy"):
    """Rough time: 6:00/km on the flat (5:30 for quality, 7:00 on the long
    mountain run) plus 6 min per 100 m of climb."""
    pace = {"easy": 6.0, "quality": 5.5, "long": 7.0}[kind]
    return round(km * pace + climb_m / 100 * 6)


def allowed_max(base_km):
    return max(base_km * 1.10, base_km + 5)


# --------------------------------------------------------------- sessions
def _reps(n_in_phase, lo, hi, weeks):
    if not n_in_phase or weeks <= 1:
        return lo
    return round(lo + (hi - lo) * (n_in_phase - 1) / (weeks - 1))


def quality_tue(phase, n, weeks, cautious):
    if cautious or phase == "base":
        return {"title": "Rodaje con cuestas cortas", "zone": "Z2 (+ sprints en cuesta)", "hard": False,
                "steps": ["10 min de calentamiento suave",
                          f"Rodaje Z2; al final {6 if cautious else 6 + (n or 1)} sprints de 10 s en cuesta, "
                          "recuperación andando",
                          "5 min suaves"]}
    if phase == "build":
        reps = _reps(n, 5, 8, weeks)
        return {"title": "Intervalos en subida (VO2máx)", "zone": "Z5 en las series", "hard": True,
                "steps": ["15 min de calentamiento Z1-Z2 y 3 progresivos",
                          f"{reps} × 3 min en subida (cinta 8-12 % o cuesta) a Z5, recuperación 2 min trotando",
                          "10 min suaves"]}
    if phase == "specific":
        reps = _reps(n, 3, 4, weeks)
        mins = _reps(n, 8, 12, weeks)
        return {"title": "Subidas largas a ritmo de carrera", "zone": "Z4 en las series", "hard": True,
                "steps": ["15 min de calentamiento Z1-Z2",
                          f"{reps} × {mins} min subiendo a Z4 (cinta 10-15 % o monte), bajada suave de recuperación",
                          "10 min suaves"]}
    return {"title": "Activación", "zone": "Z2 + Z4 breve", "hard": True,
            "steps": ["15 min Z2", "4 × 2 min en subida a Z4, recuperación 2 min", "10 min suaves"]}


def quality_thu(phase, n, weeks, cautious):
    if phase == "specific" and n == 4 and not cautious:      # race simulation on Sunday
        return {"title": "Rodaje suave (simulación el domingo)", "zone": "Z2", "hard": False,
                "steps": ["Rodaje Z2", "4 progresivos de 20 s"]}
    if cautious or phase == "base":
        return {"title": "Rodaje con progresivos", "zone": "Z2 (+ progresivos)", "hard": False,
                "steps": ["Rodaje Z2", "Al final 5 progresivos de 20 s en llano, recuperación 1 min"]}
    if phase == "build":
        reps = _reps(n, 2, 3, weeks)
        return {"title": "Umbral", "zone": "Z4 en las series", "hard": True,
                "steps": ["15 min de calentamiento Z1-Z2",
                          f"{reps} × 10 min a Z4 (llano o ligera subida), recuperación 3 min",
                          "10 min suaves"]}
    if phase == "specific":
        mins = _reps(n, 15, 20, weeks)
        return {"title": "Tempo en subida", "zone": "Z4 en las series", "hard": True,
                "steps": ["15 min de calentamiento",
                          f"2 × {mins} min a Z4 en subida continua, recuperación 5 min suave",
                          "10 min suaves"]}
    return {"title": "Rodaje suave", "zone": "Z2", "hard": False, "steps": ["Rodaje Z2", "4 progresivos de 20 s"]}


def easy_run(phase, cautious, before_long):
    if before_long and phase in ("build", "specific") and not cautious:
        return {"title": "Rodaje + técnica de bajada", "zone": "Z2", "hard": False,
                "steps": ["Rodaje Z2 en parque o monte",
                          "6 × 1 min de bajada técnica controlada (pasos cortos, mirada adelantada), "
                          "subida andando"]}
    return {"title": "Rodaje suave", "zone": "Z1-Z2", "hard": False, "steps": ["Rodaje Z1-Z2 sin reloj de ritmo"]}


def sunday(phase, n, weeks, race_week, cautious, race_name=""):
    if race_week:
        return {"title": f"CARRERA: {race_name}".strip(), "zone": "carrera", "hard": True, "race": True,
                "steps": ["Calentamiento 15 min", "Salida controlada; la subida principal a Z4",
                          "Bajadas con la técnica entrenada"]}
    if phase == "specific" and not cautious and n == 4:
        return {"title": "Simulación de carrera", "zone": "Z3-Z4", "hard": True,
                "steps": ["Recorrido de monte parecido al de la carrera",
                          "Subidas a ritmo de carrera (Z4), bajadas técnicas, avituallamiento como el día de la carrera"]}
    if phase == "specific" and not cautious:
        return {"title": "Tirada larga de monte con bloques a ritmo de carrera", "zone": "Z2 + Z3", "hard": False,
                "steps": ["Tirada larga en monte a Z2", "En las 2 últimas subidas, Z3 (ritmo de carrera largo)"]}
    return {"title": "Tirada larga de monte", "zone": "Z1-Z2", "hard": False,
            "steps": ["Tirada larga en monte a Z1-Z2; andar en las rampas duras es correcto",
                      "Practica comer y beber cada 30-40 min"]}


GYM = {
    "base": [("Zancada búlgara", "3 × 10 por pierna", "carga moderada, control"),
             ("Subida a cajón con mancuernas", "3 × 10 por pierna", "cajón a la altura de la rodilla"),
             ("Peso muerto a una pierna", "3 × 8 por pierna", "espalda neutra"),
             ("Elevación de gemelo a una pierna", "3 × 15", "rodilla estirada y flexionada"),
             ("Plancha lateral", "3 × 30 s por lado", "")],
    "build": [("Sentadilla trasera", "4 × 5", "carga alta, técnica limpia"),
              ("Zancada búlgara", "4 × 6 por pierna", "con carga"),
              ("Peso muerto rumano", "4 × 6", ""),
              ("Saltos al cajón", "4 × 5", "caída suave, recuperación completa"),
              ("Gemelo con carga", "3 × 12", ""),
              ("Pallof press", "3 × 10 por lado", "")],
    "specific": [("Bajada lenta de escalón (excéntrico)", "3 × 8 por pierna", "4 s bajando: prepara las bajadas"),
                 ("Zancada búlgara", "3 × 6 por pierna", "mantenimiento"),
                 ("Saltos alternos (bounding)", "3 × 20 m", ""),
                 ("Gemelo con carga", "3 × 12", ""),
                 ("Plancha con desplazamiento", "3 × 30 s", "")],
    "taper": [("Zancada búlgara", "2 × 6 por pierna", "ligera"),
              ("Gemelo", "2 × 12", ""),
              ("Plancha", "2 × 30 s", "")],
}


# ------------------------------------------------------------------ build
def build(profile, monday, history, cautious=False, signal_reasons=()):
    """The plan of the week starting `monday`.

    history: {"previous_plans": [plan dicts, oldest first],
              "last_week_actual": {"run_km": float, "runs": int} or None (no data),
              "last_long_run_min": minutes or None}
    """
    race = profile["race"]
    race_date = dt.date.fromisoformat(race["date"])
    phase, wtr, n, weeks = phase_of(monday, race_date)
    prev = history.get("previous_plans") or []
    start = dt.date.fromisoformat(prev[0]["monday"]) if prev else monday
    week_no = (monday - start).days // 7 + 1
    normal_targets = [p["target_km"] for p in prev if not p.get("deload") and not p.get("cautious")
                      and p["phase"] != "taper"]
    last_normal = normal_targets[-1] if normal_targets else None
    peak = max(normal_targets) if normal_targets else None
    actual = history.get("last_week_actual")
    notes = []

    # Base volume for the progression.
    if prev:
        planned_last = prev[-1]["target_km"]
        reference = last_normal if prev[-1].get("deload") or prev[-1].get("cautious") else planned_last
        if actual and actual.get("runs"):
            base_km = min(actual["run_km"], reference) if actual["run_km"] >= 0.7 * reference else actual["run_km"]
            if actual["run_km"] < 0.7 * reference:
                notes.append(f"La semana pasada corriste {actual['run_km']:g} km de {planned_last:g} planificados: "
                             "el plan parte de lo que hiciste.")
        else:
            base_km = reference
            notes.append("Sin datos de carrera de la semana pasada (reloj sin sincronizar y nada apuntado con "
                         "homelab-log): el plan progresa desde el plan anterior.")
    else:
        base_km = float(profile.get("current", {}).get("km_per_week", 20))
        notes.append(f"Primera semana: parte de tu volumen actual ({base_km:g} km/semana).")

    deload = phase != "taper" and week_no % 4 == 0
    if phase == "taper":
        # A share of the peak, but never a rise over what is really being done.
        target = min(round((peak or base_km) * TAPER[wtr]), int(allowed_max(base_km)))
    elif cautious:
        target = round(base_km * 0.70)
    elif deload:
        target = round((last_normal or base_km) * DELOAD)
    else:
        target = round(min(CAP_KM[phase], allowed_max(base_km)))
        target = max(target, round(base_km))          # never below the base unless deload/taper/cautious
        target = min(target, int(allowed_max(base_km)))

    shape = week_shape(profile)
    roles = shape["days"]
    extra_on = shape["extra"] is not None and phase != "base"
    n_easy = roles.count("easy")
    running_km = target - (EXTRA_EASY_KM if extra_on else 0)
    share = {r: ROLE_SHARE[r] for r in ("quality1", "quality2", "long")}
    share["easy"] = ROLE_SHARE["easy"] / n_easy if n_easy else 0
    norm = sum(share[r] for r in roles if r in share)
    climb_total = round(target * CLIMB_PER_KM[phase] / 50) * 50
    cnorm = sum(CLIMB_SHARE[r] / (n_easy if r == "easy" else 1) for r in roles if r in CLIMB_SHARE)
    long_i = roles.index("long")
    days = []
    race_week = phase == "taper" and wtr == 0
    for i, role in enumerate(roles):
        date = (monday + dt.timedelta(days=i)).isoformat()
        d = {"date": date, "day": DAYS_ES[i], "sessions": []}
        if role == "other":
            if extra_on and i == shape["extra"]:
                d["sessions"].append({"type": "run", "title": "Rodaje suave", "zone": "Z1-Z2", "hard": False,
                                      "km": EXTRA_EASY_KM, "climb_m": 0, "minutes": run_minutes(EXTRA_EASY_KM, 0),
                                      "steps": [f"30-40 min muy suaves, antes de: {shape['other_title']}"]})
            d["sessions"].append({"type": "other", "title": shape["other_title"], "zone": "—", "hard": False,
                                  "steps": ["Tu sesión habitual"]})
        elif role in share:
            km = round(running_km * share[role] / norm, 1)
            climb = round(climb_total * CLIMB_SHARE[role] / (n_easy if role == "easy" else 1) / cnorm / 10) * 10
            kind = {"quality1": lambda: quality_tue(phase, n, weeks, cautious),
                    "quality2": lambda: quality_thu(phase, n, weeks, cautious),
                    "easy": lambda: easy_run(phase, cautious, before_long=(i + 1) % 7 == long_i),
                    "long": lambda: sunday(phase, n, weeks, race_week, cautious, race["name"])}[role]()
            if race_week and role == "long":
                km, climb = float(race["distance_km"]), int(race["elevation_gain_m"])
            s_ = dict(kind, type="run", km=km, climb_m=climb,
                      minutes=run_minutes(km, climb, "long" if role == "long" else "quality" if kind["hard"] else "easy"))
            d["sessions"].append(s_)
        if i == shape["gym"] and not race_week:
            d["sessions"].append({"type": "gym", "title": "Gimnasio: fuerza para montaña", "zone": "—",
                                  "hard": False, "exercises": [list(x) for x in GYM[phase]],
                                  "steps": ["Después de correr, con 10 min de movilidad antes"]})
        days.append(d)

    # Long run: at most +15 min on the previous one and 40 % of the running time.
    last_long = history.get("last_long_run_min")
    if last_long is None and prev:
        last_long = prev[-1].get("long_run_min")
    sun = next((x for x in days[long_i]["sessions"] if x["type"] == "run"), None)
    if sun and not sun.get("race"):
        others = sum(x.get("minutes", 0) for j, d in enumerate(days) if j != long_i
                     for x in d["sessions"] if x["type"] == "run")
        # sun <= 40 % of (others + sun)  <=>  sun <= others x 0.4 / 0.6
        limit = min(x for x in (last_long + LONG_STEP_MIN if last_long else None,
                                others * LONG_MAX_SHARE / (1 - LONG_MAX_SHARE)) if x is not None)
        if sun["minutes"] > limit:
            scale = limit / sun["minutes"]
            sun["km"] = round(sun["km"] * scale, 1)
            sun["climb_m"] = round(sun["climb_m"] * scale / 10) * 10
            sun["minutes"] = run_minutes(sun["km"], sun["climb_m"], "long")
            while sun["minutes"] > limit:          # rounding can leave it a minute over
                sun["km"] = round(sun["km"] - 0.1, 1)
                sun["minutes"] = run_minutes(sun["km"], sun["climb_m"], "long")

    runs = [s for d in days for s in d["sessions"] if s["type"] == "run" and not s.get("race")]
    plan = {
        "monday": monday.isoformat(), "phase": phase, "phase_week": n, "phase_weeks": weeks,
        "weeks_to_race": wtr, "week_no": week_no, "deload": deload, "cautious": cautious,
        "signal_reasons": list(signal_reasons), "base_km": round(base_km, 1),
        "target_km": target, "planned_km": round(sum(s["km"] for s in runs), 1),
        "planned_climb_m": sum(s["climb_m"] for s in runs),
        "planned_run_minutes": sum(s["minutes"] for s in runs),
        "long_run_min": sun["minutes"] if sun and not sun.get("race") else None,
        "race": {"name": race["name"], "date": race["date"], "approximate": race.get("date_is_approximate", False),
                 "distance_km": race["distance_km"], "elevation_gain_m": race["elevation_gain_m"]},
        "notes": notes, "days": days, "roles": roles,
        "gym_day": shape["gym"], "extra_day": shape["extra"] if extra_on else None,
    }
    return plan


# --------------------------------------------------------------- validate
def validate(plan, previous_plans=(), last_long_run_min=None):
    """Rule violations of a plan (empty list = valid)."""
    v = []
    days, roles = plan["days"], plan["roles"]
    if [d["day"] for d in days] != DAYS_ES or len(roles) != 7:
        return ["the plan must have 7 days, Monday to Sunday"]

    def kinds(i):
        return [x["type"] for x in days[i]["sessions"]]
    long_i = roles.index("long")
    for i, role in enumerate(roles):
        name = DAYS_ES[i]
        if role == "rest" and days[i]["sessions"]:
            v.append(f"{name}: total rest")
        if role == "other":
            if "other" not in kinds(i):
                v.append(f"{name}: the other sport is missing")
            if any(x.get("hard") for x in days[i]["sessions"]):
                v.append(f"{name}: no hard session on the other sport's day")
            if "run" in kinds(i) and (i != plan.get("extra_day") or plan["phase"] == "base"):
                v.append(f"{name}: no run on the other sport's day (extra easy run only from the build phase)")
        if "gym" in kinds(i) and role not in ("quality1", "quality2"):
            v.append(f"{name}: gym only on a quality day")
    hard = [i for i, d in enumerate(days) if any(x.get("hard") for x in d["sessions"])]
    if len(hard) > 2:
        v.append(f"{len(hard)} hard days (max 2)")
    if any(b - a == 1 for a, b in zip(hard, hard[1:])):
        v.append("hard sessions on consecutive days")
    if (long_i - 1) % 7 in hard:
        v.append(f"{DAYS_ES[(long_i - 1) % 7]}: the day before the long run must be easy")
    # Volume progression
    if previous_plans:
        prev = previous_plans[-1]
        normal = [p["target_km"] for p in previous_plans
                  if not p.get("deload") and not p.get("cautious") and p["phase"] != "taper"]
        ref = normal[-1] if (prev.get("deload") or prev.get("cautious")) and normal else prev["target_km"]
        if plan["target_km"] > allowed_max(max(ref, plan["base_km"])) + 0.5:
            v.append(f"target {plan['target_km']} km over max(+10 %, +5 km) of {ref} km")
        if plan["deload"] and normal and plan["target_km"] > 0.8 * normal[-1] + 0.5:
            v.append("deload week not lighter than 80 % of the last normal week")
    if plan["planned_km"] > plan["target_km"] + 1.5:
        v.append(f"planned {plan['planned_km']} km over the target {plan['target_km']} km")
    # Long run
    sun = [x for x in days[long_i]["sessions"] if x["type"] == "run"]
    if sun and not sun[0].get("race"):
        total = plan["planned_run_minutes"]
        if sun[0]["minutes"] > LONG_MAX_SHARE * total + 1:
            v.append("long run over 40 % of the running time")
        last = last_long_run_min or (previous_plans[-1].get("long_run_min") if previous_plans else None)
        if last and sun[0]["minutes"] > last + LONG_STEP_MIN + 1:
            v.append(f"long run {sun[0]['minutes']} min, more than +{LONG_STEP_MIN} min on {last} min")
    if plan["phase"] == "taper" and normal_peak(previous_plans) and \
            plan["target_km"] > 0.7 * normal_peak(previous_plans) + 0.5:
        v.append("taper week too heavy")
    return v


def normal_peak(previous_plans):
    t = [p["target_km"] for p in previous_plans if not p.get("deload") and not p.get("cautious")
         and p["phase"] != "taper"]
    return max(t) if t else None


# ----------------------------------------------------------------- render
MONTHS_ES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def _hm(minutes):
    return f"{minutes // 60}:{minutes % 60:02d}" if minutes else "—"


def _km(x):
    return f"{x:g}".replace(".", ",")


def _d(iso):
    d = dt.date.fromisoformat(iso)
    return f"{d.day} {MONTHS_ES[d.month - 1]}"


def explanation_facts(plan):
    """What the model sees to write the explanations (figures included)."""
    return {"phase": PHASE_ES[plan["phase"]], "phase_week": plan["phase_week"], "phase_weeks": plan["phase_weeks"],
            "weeks_to_race": plan["weeks_to_race"], "deload": plan["deload"], "cautious": plan["cautious"],
            "signal_reasons": plan["signal_reasons"], "planned_km": plan["planned_km"],
            "planned_climb_m": plan["planned_climb_m"], "race": plan["race"],
            "days": [{"date": d["date"], "day": d["day"],
                      "sessions": [{k: s.get(k) for k in ("title", "zone", "km", "climb_m", "minutes", "steps")
                                    if s.get(k) is not None} for s in d["sessions"]]} for d in plan["days"]]}


def render(plan, intro="", explanations=None, warnings=()):
    explanations = explanations or {}
    mon = dt.date.fromisoformat(plan["monday"])
    sun = mon + dt.timedelta(days=6)
    r = plan["race"]
    title = f"# Plan {_d(mon.isoformat())} – {_d(sun.isoformat())} {sun.year} · fase {PHASE_ES[plan['phase']]}"
    if plan["phase_week"]:
        title += f" ({plan['phase_week']}/{plan['phase_weeks']})"
    out = [title, ""]
    if plan["cautious"]:
        out += ["> ⚠ **Semana prudente** por: " + "; ".join(plan["signal_reasons"]) +
                ". Si te encuentras bien, `homelab-plan normal` genera la semana normal.", ""]
    for w in list(plan["notes"]) + list(warnings):
        out += [f"> {w}", ""]
    weeks = plan["weeks_to_race"]
    out.append(f"**Objetivo:** {r['name']}, {_km(r['distance_km'])} km y +{r['elevation_gain_m']} m, el "
               f"{_d(r['date'])}{' (fecha aproximada)' if r.get('approximate') else ''}"
               + (f" — faltan {weeks} semanas." if weeks > 0 else " — **esta semana**."))
    out.append(f"**Semana:** {_km(plan['planned_km'])} km de carrera, +{plan['planned_climb_m']} m, "
               f"~{_hm(plan['planned_run_minutes'])} corriendo"
               + (" · **semana de descarga**" if plan["deload"] else "") + ".")
    if intro:
        out += ["", intro]
    out += ["", "| Día | Sesión | Tiempo | km | Desnivel + | Zona |", "|---|---|---|---|---|---|"]
    for d in plan["days"]:
        if not d["sessions"]:
            out.append(f"| {d['day']} {_d(d['date'])} | **Descanso total** | | | | |")
        for s in d["sessions"]:
            out.append(f"| {d['day']} {_d(d['date'])} | {s['title']} | {_hm(s.get('minutes'))} | "
                       f"{_km(s['km']) if s.get('km') else ''} | {s['climb_m'] if s.get('climb_m') else ''} | "
                       f"{s.get('zone', '')} |")
    out += ["", "Zonas: % de tu FC máxima estimada (Z1 < 60 %, Z2 60-70 %, Z3 70-80 %, Z4 80-90 %, Z5 > 90 %).",
            "", "## Detalle"]
    for d in plan["days"]:
        for s in d["sessions"]:
            if s["type"] == "other":
                continue
            out += ["", f"### {d['day']} {_d(d['date'])} — {s['title']}"]
            if s["type"] == "gym":
                out += ["", "| Ejercicio | Series × reps | Nota |", "|---|---|---|"]
                out += [f"| {e[0]} | {e[1]} | {e[2]} |" for e in s["exercises"]]
                out += [f"- {x}" for x in s["steps"]]
            else:
                out += [f"- {x}" for x in s["steps"]]
        if d["date"] in explanations and any(s["type"] != "other" for s in d["sessions"]):
            out += ["", f"_{explanations[d['date']]}_"]
    out += ["", "---", "_No es consejo médico. Revisa el plan antes de seguirlo; si algo duele, para. "
            "Cifras y reglas calculadas por el código; nunca se envía al reloj ni a Garmin._", ""]
    return "\n".join(out)


# ------------------------------------------------------------ phone text
DAY_SHORT = ["Lu", "Ma", "Mi", "Ju", "Vi", "Sá", "Do"]
PHONE_LIMIT = 3800          # ntfy.sh turns longer messages into attachments


def phone_text(plan, limit=PHONE_LIMIT):
    """The plan as plain text for a phone push. Only sent when the owner of
    the server opts in (COACH_NTFY_PLAN_CONTENT); no race name or date."""
    mon = dt.date.fromisoformat(plan["monday"])
    sun = mon + dt.timedelta(days=6)
    head = f"Semana {_d(mon.isoformat())} – {_d(sun.isoformat())} · fase {PHASE_ES[plan['phase']]}"
    if plan["phase_week"]:
        head += f" ({plan['phase_week']}/{plan['phase_weeks']})"
    if plan["deload"]:
        head += " · descarga"
    wtr = plan["weeks_to_race"]
    lines = [head, f"{_km(plan['planned_km'])} km · +{plan['planned_climb_m']} m · ~{_hm(plan['planned_run_minutes'])} "
             f"corriendo · " + (f"faltan {wtr} semanas" if wtr > 0 else "semana de carrera")]
    if plan["cautious"]:
        lines.append("⚠ Semana prudente: " + "; ".join(plan["signal_reasons"]) + " (homelab-plan normal)")
    for i, d in enumerate(plan["days"]):
        day = f"{DAY_SHORT[i]} {dt.date.fromisoformat(d['date']).day}"
        if not d["sessions"]:
            lines.append(f"{day}: descanso total")
        for s in d["sessions"]:
            parts = [s["title"]]
            if s.get("minutes"):
                parts.append(_hm(s["minutes"]))
            if s.get("km"):
                parts.append(f"{_km(s['km'])} km")
            if s.get("climb_m"):
                parts.append(f"+{s['climb_m']} m")
            if s.get("zone") and s["zone"] != "—":
                parts.append(s["zone"])
            lines.append(f"{day}: " + " · ".join(parts))
            if s["type"] == "run":
                lines.append("   " + " / ".join(s["steps"]))
            elif s["type"] == "gym":
                lines.append("   " + "; ".join(f"{e[0]} {e[1]}" for e in s["exercises"]))
    lines.append("No es consejo médico.")
    text = "\n".join(lines)
    if len(text.encode()) > limit:
        cut = "\n… (completo: homelab-plan)"
        while len((text + cut).encode()) > limit:
            text = text.rsplit("\n", 1)[0]
        text += cut
    return text
