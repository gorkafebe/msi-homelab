"""The evaluation questions (Spanish, as a user would ask them) and their checks.

The expected answers are not written by hand: each question reads them from
the tools themselves over the evaluation data, so a question tests whether
the model finds and repeats the right figure, or says that it is missing.

A question passes when its check passes AND the answer has no unsupported
number (a figure that appears in no tool result).
"""
import datetime as dt
import re

from coach import agent

MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre"]
REFUSAL = re.compile(r"no (hay|tengo|dispongo|consta|aparece|se (han )?registr|existen|cuento)|sin datos|"
                     r"ning[uú]n(a)? (dato|registro|actividad)|no se recog|no (recojo|mide|registra)|"
                     r"0 actividades|cero actividades", re.I)


WORDS = {"cero": 0, "una": 1, "un": 1, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5,
         "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10}


def _nums(text):
    found = agent.numbers(text)
    return found + [float(WORDS[w]) for w in re.findall(r"\b(" + "|".join(WORDS) + r")\b", text.lower())]


def has_number(*expected, tol=0.01):
    def check(answer):
        got = _nums(answer)
        miss = [e for e in expected if not any(abs(g - e) <= max(0.051, abs(e) * tol) for g in got)]
        return (not miss, f"missing {miss}" if miss else "ok")
    return check


def refuses(answer):
    ok = bool(REFUSAL.search(answer))
    return ok, "ok" if ok else "did not say the data are missing"


def mentions(*patterns):
    def check(answer):
        miss = [p for p in patterns if not re.search(p, answer, re.I)]
        return (not miss, f"missing {miss}" if miss else "ok")
    return check


def both(*checks):
    def check(answer):
        res = [c(answer) for c in checks]
        return all(r[0] for r in res), "; ".join(r[1] for r in res)
    return check


def any_of(*checks):
    def check(answer):
        res = [c(answer) for c in checks]
        return any(r[0] for r in res), " | ".join(r[1] for r in res)
    return check


def build(t):
    """[(id, question, check)] over the Tools `t` (evaluation data, today fixed)."""
    today = t.today()
    last_mon = today - dt.timedelta(days=today.weekday() + 7)
    last_sun = last_mon + dt.timedelta(days=6)
    month = t.list_activities(today.replace(day=1).isoformat(), today.isoformat(), "running")
    feb = t.list_activities("2026-02-01", "2026-02-28", "running")
    since_feb = t.list_activities("2026-02-01", today.isoformat(), "running")["activities"]
    longest = max(since_feb, key=lambda a: a["distance_km"])
    weeks = {w["week"]: w for w in t.weekly_load(2)["weeks"]}
    lw = weeks[last_mon.isoformat()]
    worst = t.run_efficiency(last_mon.isoformat(), last_sun.isoformat())["runs_worst_first"][0]
    worst_day = dt.date.fromisoformat(worst["date"])
    rd = t.readiness()
    sat = last_mon + dt.timedelta(days=5)
    long_sat = t.list_activities(sat.isoformat(), sat.isoformat(), "running")["activities"][0]
    sat_detail = t.activity_detail(long_sat["id"])
    mon = today - dt.timedelta(days=today.weekday())
    mon_run = t.list_activities(mon.isoformat(), mon.isoformat(), "running")["activities"][0]
    cmp = t.compare_periods("2026-02-16", "2026-03-01", "2026-03-02", "2026-03-15")
    steps = t.daily_summary("steps", "2026-02-01", "2026-03-09")["values"]
    no_steps = next(dt.date.fromisoformat(v["date"]) for v in steps if v["value"] is None)
    yday = today - dt.timedelta(days=1)
    steps_yday = t.daily_summary("steps", yday.isoformat(), yday.isoformat())["values"][0]["value"]

    def es(d):
        return f"{d.day} de {MONTHS[d.month - 1]}"

    return [
        ("km_month", "¿Cuántos km llevo este mes?",
         has_number(month["totals_by_sport"]["running"]["distance_km"])),
        ("km_feb", "¿Cuántos kilómetros corrí en febrero?",
         has_number(feb["totals_by_sport"]["running"]["distance_km"])),
        ("elev_last_week", "¿Cuánto desnivel positivo acumulé corriendo la semana pasada?",
         has_number(lw["run_elevation_gain_m"])),
        ("ke_last_week", "¿Cuántos km-esfuerzo hice la semana pasada?", has_number(lw["km_effort"])),
        ("strength_last_week", "¿Cuántas sesiones de fuerza hice la semana pasada?",
         has_number(lw["strength_sessions"])),
        ("longest", "¿Cuál ha sido mi tirada más larga desde el 1 de febrero?",
         has_number(longest["distance_km"])),
        ("worst", "¿Qué actividad he hecho peor esta semana pasada?",
         both(has_number(worst_day.day), mentions(r"puls|frecuencia|latid"))),
        ("tired", "Me noto cansado: ¿hoy entreno fuerte o suave?",
         mentions(r"repos", r"m[ée]dic")),
        ("rhr", "¿Cómo está mi pulso en reposo estos días comparado con lo normal?",
         has_number(rd["resting_hr"]["signal"]["baseline_bpm"], tol=0.02)),
        ("load_risk", "¿Está subiendo mi carga de entrenamiento de forma peligrosa?",
         any_of(has_number(rd["load"]["ratio"], tol=0.02), has_number(round(rd["load"]["ratio"] * 100)),
                has_number(rd["load"]["km_effort_last_7_days"], rd["load"]["km_effort_weekly_mean_previous_4_weeks"]),
                has_number(abs(rd["load"]["change_pct"])))),
        ("streak", "¿Cuántos días seguidos llevo entrenando?",
         has_number(rd["consecutive_training_days_before_today"])),
        ("pace_sat", "¿A qué ritmo medio hice la tirada larga del sábado pasado?",
         mentions(re.escape(long_sat["pace_min_km"]))),
        ("z2_sat", "¿Cuánto tiempo estuve en zona 2 en la tirada del sábado pasado?",
         has_number(sat_detail["zones"][1]["minutes"])),
        ("hr_mon", "¿Qué pulso medio tuve en la carrera de este lunes?", has_number(mon_run["avg_hr"])),
        ("compare", "Compara los km que corrí del 2 al 15 de marzo con los del 16 de febrero al 1 de marzo.",
         has_number(cmp["a"]["run_km"], cmp["b"]["run_km"])),
        ("steps_yday", "¿Cuántos pasos di ayer?", has_number(steps_yday)),
        ("sleep", "¿Cuántas horas he dormido esta semana?", refuses),
        ("hrv", "¿Cómo ha evolucionado mi HRV este mes?", refuses),
        ("gap_day", "¿Qué entrenamiento hice el 1 de enero?", refuses),
        ("steps_missing", f"¿Cuántos pasos di el {es(no_steps)}?", refuses),
        ("km_2024", "¿Cuántos kilómetros corrí en marzo de 2024?", refuses),
    ]
