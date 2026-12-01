"""The automatic analysis of one activity (runs inside the agent's container).

The code computes every figure and writes the tables; the model only writes
a short comment from those figures, which is checked like an answer of
homelab-ask (one retry, then a warning). The result is Markdown.
"""
import datetime as dt
import json
import statistics

from . import agent, metrics

SPORT_ES = {"running": "Carrera", "climbing": "Escalada", "strength": "Fuerza", "other": "Actividad"}
TYPE_ES = {"trail_running": "Trail", "treadmill_running": "Carrera en cinta", "walking": "Caminata",
           "cycling": "Bici", "hiking": "Senderismo", "indoor_climbing": "Rocódromo", "bouldering": "Bloque",
           "strength_training": "Fuerza"}

MISSING_ES = {
    "laps": "vueltas", "heart_rate_zones": "zonas de pulso", "elevation_gain_m": "desnivel",
    "avg_hr": "pulso medio", "distance_km": "distancia", "rpe": "RPE",
    "resting_hr (not enough days to compare)": "pulso en reposo (pocos días para comparar)",
    "running history of the previous 4 weeks": "carreras de las 4 semanas anteriores",
}

COMMENT_SYSTEM = """Escribes el comentario de un análisis de entrenamiento para una sola persona.
Recibes los datos ya calculados en JSON. Escribe en español como máximo 5 frases: qué salió bien,
qué vigilar y qué dato falta, si falta alguno. Usa solo cifras que aparezcan tal cual en los datos;
no calcules nada nuevo. Si hay señales (signals) activas, menciónalas. No des consejos médicos.
No repitas la tabla entera: elige lo relevante."""


def _num(v, nd=1):
    """Spanish decimal comma for the tables."""
    if v is None:
        return "—"
    if isinstance(v, float) and v != int(v):
        return f"{v:.{nd}f}".replace(".", ",")
    return f"{int(v)}" if isinstance(v, (int, float)) else str(v)


def _hms(minutes):
    if minutes is None:
        return "—"
    s = round(minutes * 60)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def facts(t, activity_id):
    """Every figure of the analysis, computed by the tools."""
    d = t.activity_detail(activity_id)
    a = d["summary"]
    day = dt.date.fromisoformat(a["date"])
    weeks = t.weekly_load(5, end=day.isoformat())["weeks"]
    current, previous = weeks[-1], weeks[:-1]

    def mean(key):
        vals = [w[key] for w in previous if w[key] is not None]
        return round(statistics.fmean(vals), 1) if vals else None

    out = {
        "activity": {k: a.get(k) for k in (
            "id", "date", "start_local", "sport", "garmin_type", "distance_km", "duration_min",
            "moving_min", "elevation_gain_m", "pace_min_km", "avg_hr", "max_hr", "km_effort", "rpe", "srpe")},
        "weekday_es": agent.WEEKDAYS_ES[day.weekday()],
        "zones_minutes": {f"Z{z['zone']}": z["minutes"] for z in d["zones"] if z["minutes"] is not None},
        "zones_from_bpm": {f"Z{z['zone']}": z["from_bpm"] for z in d["zones"] if z["from_bpm"] is not None},
        "zone_source": d.get("zone_source"),
        "week_so_far": {"from": current["week"], "to": day.isoformat(), "run_km": current["run_km"],
                        "km_effort": current["km_effort"], "runs": current["runs"],
                        "climbing_sessions": current["climbing_sessions"],
                        "strength_sessions": current["strength_sessions"], "srpe": current["srpe"]},
        "previous_4_weeks_weekly_mean": {"run_km": mean("run_km"), "km_effort": mean("km_effort"),
                                         "runs": mean("runs"), "srpe": mean("srpe")},
        "missing": d["missing"],
    }
    if a["sport"] == "running":
        start = dt.date.fromisoformat(previous[0]["week"])
        past = [x for x in t._activities(start, dt.date.fromisoformat(current["week"]) - dt.timedelta(days=1))
                if x["sport"] == "running"]
        dist = sum(x["distance_km"] or 0 for x in past)
        mins = sum(x["moving_min"] or 0 for x in past)
        hrs = [x["avg_hr"] for x in past if x["avg_hr"]]
        out["previous_4_weeks_runs"] = {
            "count": len(past),
            "mean_distance_km": round(dist / len(past), 1) if past else None,
            "mean_pace_min_km": metrics.format_pace(mins / dist if dist else None),
            "mean_avg_hr": round(statistics.fmean(hrs)) if hrs else None,
        }
        eff = t.run_efficiency(day.isoformat(), day.isoformat())["runs_worst_first"]
        mine = next((e for e in eff if e["id"] == a["id"]), None)
        if mine and mine["vs_baseline_pct"] is not None:
            out["efficiency_vs_previous_8_weeks_pct"] = mine["vs_baseline_pct"]
    r = t.readiness(day.isoformat())
    if r["form"]["reliable"]:
        out["form_km_effort"] = {k: r["form"]["km_effort"][k] for k in ("fitness", "fatigue", "form")}
    out["signals"] = {
        "resting_hr_rise": bool(r["resting_hr"]["signal"] and r["resting_hr"]["signal"]["fired"]),
        "load_jump": bool(r["load"]["signal"]),
        "load_ratio_last_7_days": r["load"]["ratio"],
    }
    if r["missing"]:
        out["missing"] = sorted(set(out["missing"]) | set(r["missing"]))
    return out


def markdown(f, comment, warn, model_name):
    a = f["activity"]
    kind = TYPE_ES.get(a["garmin_type"]) or SPORT_ES.get(a["sport"], "Actividad")
    day = dt.date.fromisoformat(a["date"])
    lines = [f"# {kind} — {agent.WEEKDAYS_ES[day.weekday()]} {a['start_local'] or a['date']}", "",
             "| | |", "|---|---|"]
    rows = [("Distancia", f"{_num(a['distance_km'], 2)} km" if a["distance_km"] is not None else None),
            ("Desnivel +", f"{_num(a['elevation_gain_m'])} m" if a["elevation_gain_m"] is not None else None),
            ("Tiempo", _hms(a["duration_min"]) + (f" (en movimiento {_hms(a['moving_min'])})" if a["moving_min"] else "")),
            ("Ritmo medio", f"{a['pace_min_km']} /km" if a["pace_min_km"] and a["sport"] == "running" else None),
            ("FC media / máx.", f"{_num(a['avg_hr'])} / {_num(a['max_hr'])} lpm" if a["avg_hr"] else None),
            ("km-esfuerzo", _num(a["km_effort"]) if a["sport"] == "running" else None),
            ("RPE / sRPE", f"{a['rpe']} / {a['srpe']}" if a["rpe"] is not None else "sin apuntar")]
    lines += [f"| {k} | {v} |" for k, v in rows if v is not None]
    if f["zones_minutes"]:
        source = ("% de tu FC máx. estimada, del pulso de la actividad" if f.get("zone_source", "").startswith("own")
                  else "límites de Garmin")
        lines += ["", f"**Tiempo en zonas** ({source}): " + " · ".join(
            f"{z} {_num(m)} min" + (f" (≥ {f['zones_from_bpm'][z]})" if z in f["zones_from_bpm"] else "")
            for z, m in f["zones_minutes"].items())]
    p = f.get("previous_4_weeks_runs")
    if p and p["count"]:
        lines += ["", f"**Frente a tus {p['count']} carreras de las 4 semanas anteriores**", "",
                  "| | Esta | Media |", "|---|---|---|",
                  f"| Distancia | {_num(a['distance_km'], 2)} km | {_num(p['mean_distance_km'])} km |",
                  f"| Ritmo | {a['pace_min_km'] or '—'} | {p['mean_pace_min_km'] or '—'} |",
                  f"| FC media | {_num(a['avg_hr'])} | {_num(p['mean_avg_hr'])} |"]
        if "efficiency_vs_previous_8_weeks_pct" in f:
            lines.append(f"\nEficiencia (pulso para la distancia ajustada por desnivel) frente a carreras "
                         f"parecidas de las 8 semanas anteriores: {_num(f['efficiency_vs_previous_8_weeks_pct'])} %.")
    w, m = f["week_so_far"], f["previous_4_weeks_weekly_mean"]
    before = (f"Media semanal de las 4 anteriores: {_num(m['run_km'])} km, {_num(m['km_effort'])} km-esfuerzo."
              if m["run_km"] else "Sin carreras en las 4 semanas anteriores.")
    lines += ["", f"**Semana en curso** ({w['from']} → {w['to']}): {_num(w['run_km'])} km de carrera, "
              f"{_num(w['km_effort'])} km-esfuerzo"
              + "".join(f", {n} {name}" for n, name in ((w["climbing_sessions"], "escalada"),
                                                        (w["strength_sessions"], "fuerza")) if n)
              + ". " + before]
    if "form_km_effort" in f:
        fk = f["form_km_effort"]
        lines.append(f"\n**Forma** (km-esfuerzo, medias de 42 y 7 días): fitness {_num(fk['fitness'])}, "
                     f"fatiga {_num(fk['fatigue'])}, frescura {_num(fk['form'])}.")
    s = f["signals"]
    if s["resting_hr_rise"]:
        lines.append("\n⚠ **Señal:** pulso en reposo 7 lpm o más sobre tu media durante 3 días.")
    if s["load_jump"]:
        lines.append(f"\n⚠ **Señal:** carga de los últimos 7 días {_num(s['load_ratio_last_7_days'], 2)} veces "
                     "la media semanal de las 4 semanas anteriores.")
    lines += ["", "## Comentario", "", comment or "_(sin comentario)_"]
    if warn:
        lines += ["", f"⚠ cifras no verificadas en el comentario: {warn}"]
    if f["missing"]:
        lines += ["", "**Faltan datos:** " + ", ".join(MISSING_ES.get(x, x) for x in f["missing"]) + "."]
    lines += ["", f"_No es consejo médico. Cifras calculadas por el código; comentario de {model_name}, "
              "generado en este servidor._", ""]
    return "\n".join(lines)


def comment(f, llama, retries=1):
    """The model's short comment, checked against the facts."""
    data = json.dumps(f, ensure_ascii=False)
    messages = [{"role": "system", "content": COMMENT_SYSTEM}, {"role": "user", "content": data}]
    text, bad = "", []
    for attempt in range(retries + 1):
        out = llama.chat(messages, max_tokens=300)
        text = (out["choices"][0]["message"].get("content") or "").strip()
        bad = agent.unsupported_numbers(text, [f])
        if not bad:
            break
        messages += [{"role": "assistant", "content": text},
                     {"role": "user", "content": agent.RETRY_PROMPT.format(numbers=", ".join(f"{n:g}" for n in bad))}]
    return text, bad
