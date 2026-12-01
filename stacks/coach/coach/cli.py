"""Entry point inside the agent's container (no network, read-only).

    python3 -m coach.cli ask "question"     answer one question
    python3 -m coach.cli prime              save the model's prompt prefix
    python3 -m coach.cli scan <days>        list the watch's recent activities (no model)
    python3 -m coach.cli analyze <id>       write the analysis of one activity (Markdown in JSON)
    python3 -m coach.cli plan <monday> [normal]   the plan of that week (JSON + Markdown)

Reads its settings from /run/secrets/agent.conf (KEY=value lines; only the
keys below are used) and the environment that bin/homelab-ask sets:
COACH_MODEL (model file name), COACH_TZ. Talks to InfluxDB and to the model
through Unix sockets only. Progress goes to stderr, one short line per step;
the result goes to stdout as one JSON object, which the host script prints
and stores. Nothing is written inside the container.
"""
import datetime as dt
import json
import os
import sys
import tomllib

from . import agent, analysis, influx, tools
from . import plan as plan_mod

CONF = os.environ.get("COACH_CONF", "/run/secrets/agent.conf")
PROFILE = os.environ.get("COACH_PROFILE", "/run/secrets/athlete.toml")
PLANS = os.environ.get("COACH_PLANS", "/training/plans")
INFLUX_SOCKET = os.environ.get("COACH_INFLUX", "unix:///influx/influxdb.sock")
LLAMA_SOCKET = os.environ.get("COACH_LLAMA", "/llm/llama.sock")
MANUAL_LOG = os.environ.get("COACH_MANUAL_LOG", "/training/log.jsonl")

STEP_WORDS = {
    "list_activities": "consultando actividades",
    "activity_detail": "leyendo el detalle de una actividad",
    "daily_summary": "leyendo datos diarios",
    "weekly_load": "calculando la carga semanal",
    "run_efficiency": "comparando la eficiencia de las carreras",
    "readiness": "revisando pulso en reposo y carga reciente",
    "compare_periods": "comparando periodos",
    "data_coverage": "comprobando qué datos hay",
}


def read_conf(path):
    conf = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                conf[k.strip()] = v.strip().strip('"').strip("'")
    return conf


def progress(event, detail=None):
    if event == "tool":
        name, args = detail
        span = ""
        if isinstance(args, dict) and args.get("start") and args.get("end"):
            span = f" {args['start']} → {args['end']}"
        print(f"· {STEP_WORDS.get(name, name)}{span}…", file=sys.stderr, flush=True)
    elif event == "writing":
        print("· redactando…", file=sys.stderr, flush=True)
    elif event == "retry":
        print("· la respuesta tenía cifras sin respaldo: se pide que la corrija…", file=sys.stderr, flush=True)


def load_profile():
    try:
        with open(PROFILE, "rb") as f:
            return tomllib.load(f)
    except FileNotFoundError:
        return None


PLAN_SYSTEM = """Explicas un plan semanal de entrenamiento ya decidido, para una sola persona que prepara
una carrera de montaña. Recibes el plan en JSON. Devuelve JSON con:
- "intro": 2 o 3 frases sobre el objetivo de esta semana dentro de la fase;
- "days": para cada día con sesiones de carrera o gimnasio, {"date": fecha, "text": 1 o 2 frases sobre para
  qué sirve la sesión y cómo debe sentirse}.
No cambies ni añadas cifras: usa solo las que aparecen en el plan. No digas que una sesión simula la
carrera salvo que su título lo diga. En fase base el objetivo es construir el hábito y la base aeróbica,
no la carrera. En español. Sin consejos médicos."""

PLAN_SCHEMA = {"type": "object", "required": ["intro", "days"], "properties": {
    "intro": {"type": "string"},
    "days": {"type": "array", "items": {"type": "object", "required": ["date", "text"],
                                        "properties": {"date": {"type": "string"}, "text": {"type": "string"}}}}}}


def explain(p, llama):
    """Model explanations; any text with a figure not in the plan is dropped."""
    facts = plan_mod.explanation_facts(p)
    out = llama.chat([{"role": "system", "content": PLAN_SYSTEM},
                      {"role": "user", "content": json.dumps(facts, ensure_ascii=False)}],
                     max_tokens=900, json_schema=PLAN_SCHEMA)
    try:
        data = json.loads(out["choices"][0]["message"].get("content") or "{}")
    except ValueError:
        return "", {}, ["explicaciones omitidas: el modelo no devolvió JSON válido"]
    dropped = []
    intro = data.get("intro", "")
    if agent.unsupported_numbers(intro, [facts]):
        intro, dropped = "", ["introducción"]
    dates = {d["date"] for d in p["days"]}
    texts = {}
    for d in data.get("days", []):
        if d.get("date") in dates and d.get("text"):
            if agent.unsupported_numbers(d["text"], [facts]):
                dropped.append(d["date"])
            else:
                texts[d["date"]] = d["text"].strip()
    warn = [f"explicaciones omitidas por cifras no verificadas: {', '.join(dropped)}"] if dropped else []
    return intro.strip(), texts, warn


def make_plan(t, profile, monday, llama, normal=False):
    previous = []
    if os.path.isdir(PLANS):
        for name in sorted(os.listdir(PLANS)):
            if name.endswith(".json") and name[:10] < monday.isoformat():
                with open(os.path.join(PLANS, name), encoding="utf-8") as f:
                    previous.append(json.load(f))
    last_sun = monday - dt.timedelta(days=1)
    week = t.weekly_load(1, end=last_sun.isoformat())["weeks"][0]
    actual = {"runs": week["runs"], "run_km": week["run_km"]} if week["runs"] else None
    runs = t.list_activities((monday - dt.timedelta(days=7)).isoformat(), last_sun.isoformat(), "running")
    durations = [a["duration_min"] for a in runs["activities"] if a.get("duration_min")]
    r = t.readiness(last_sun.isoformat())
    reasons = []
    if r["resting_hr"]["signal"] and r["resting_hr"]["signal"]["fired"]:
        reasons.append("pulso en reposo 7 lpm o más sobre tu media durante 3 días")
    if r["load"]["signal"]:
        reasons.append("carga de los últimos 7 días más de 1,5 veces la media de las 4 semanas anteriores")
    cautious = bool(reasons) and not normal
    p = plan_mod.build(profile, monday, {"previous_plans": previous, "last_week_actual": actual,
                                         "last_long_run_min": max(durations) if durations else None},
                       cautious=cautious, signal_reasons=reasons)
    violations = plan_mod.validate(p, previous, max(durations) if durations else None)
    if violations:
        raise SystemExit("plan rejected by the validator: " + "; ".join(violations))
    warnings = []
    lm = t.load_model(last_sun.isoformat())
    if lm["reliable"]:
        k = lm["km_effort"]
        warnings.append(f"Forma (km-esfuerzo): fitness {k['fitness']:g}, fatiga {k['fatigue']:g}, "
                        f"frescura {k['form']:g} (fitness hace una semana: {k['fitness_7_days_ago']:g}).")
    else:
        warnings.append("Forma y fatiga no calculadas: el reloj no envía datos desde hace "
                        f"{lm['days_since_watch_data'] if lm['days_since_watch_data'] is not None else '?'} días.")
    if reasons and normal:
        warnings.append("⚠ Semana normal pedida a pesar de: " + "; ".join(reasons) + ".")
    intro, texts, warn = explain(p, llama)
    return p, plan_mod.render(p, intro, texts, warnings + warn)


def main(argv):
    model = os.environ.get("COACH_MODEL", "")
    llama = agent.Llama(LLAMA_SOCKET)
    cache = agent.prefix_cache_name(model)
    if argv[:1] == ["prime"]:
        llama.prime(cache)
        print(json.dumps({"primed": cache}))
        return 0
    usage = 'usage: coach.cli ask "question" | prime | scan <days> | analyze <activity id> | plan <monday> [normal]'
    if len(argv) not in (2, 3) or argv[0] not in ("ask", "scan", "analyze", "plan") or not argv[1].strip() \
            or (len(argv) == 3 and argv[:1] + argv[2:] != ["plan", "normal"]):
        print(usage, file=sys.stderr)
        return 2
    conf = read_conf(CONF)
    queries = []
    reader = influx.InfluxReader(INFLUX_SOCKET, conf.get("INFLUXDB_READ_USER", "garmin_reader"),
                                 conf["INFLUXDB_READ_PASSWORD"], log=queries.append)
    profile = load_profile()
    hr = (profile or {}).get("heart_rate", {})
    t = tools.Tools(reader, tz=os.environ.get("COACH_TZ", "UTC"), manual_log=MANUAL_LOG,
                    hr_max=hr.get("max_bpm"), zone_floors_pct=tuple(hr.get("zone_floors_pct", (50, 60, 70, 80, 90))),
                    plans_dir=PLANS)

    if argv[0] == "plan":
        if not profile:
            print("no athlete profile (athlete.toml)", file=sys.stderr)
            return 1
        monday = dt.date.fromisoformat(argv[1])
        if monday.weekday() != 0:
            print("the plan starts on a Monday", file=sys.stderr)
            return 2
        p, md = make_plan(t, profile, monday, llama, normal=len(argv) == 3)
        print(json.dumps({"plan": p, "markdown": md, "queries": queries}, ensure_ascii=False))
        return 0

    if argv[0] == "scan":           # the watch's activities of the last N days (no model)
        days = int(argv[1])
        today = t.today()
        acts = t.list_activities((today - dt.timedelta(days=days)).isoformat(), today.isoformat())["activities"]
        print(json.dumps({"activities": [{k: a.get(k) for k in ("id", "date", "start_local", "sport", "rpe")}
                                         for a in acts if a.get("id")], "queries": queries}))
        return 0

    if argv[0] == "analyze":
        f = analysis.facts(t, argv[1])
        text, bad = analysis.comment(f, llama)
        md = analysis.markdown(f, text, ", ".join(f"{n:g}" for n in bad), model or "el modelo local")
        print(json.dumps({"id": f["activity"]["id"], "date": f["activity"]["date"], "markdown": md,
                          "unsupported_numbers": bad, "queries": queries}, ensure_ascii=False))
        return 0

    # The saved system+tools prefix: restore it, or make it now (first run of
    # this model, or after the prompt or the tools changed).
    if not llama.restore(cache):
        print("· preparando la caché del modelo (solo la primera vez)…", file=sys.stderr, flush=True)
        llama.prime(cache)
    res = agent.ask(argv[1].strip(), t, llama, progress=progress)
    res["queries"] = queries
    res["model"] = model
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
