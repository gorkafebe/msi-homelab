"""homelab-plan: the weekly plan.

    homelab-plan                     show the latest plan (this week's, or next week's once made)
    homelab-plan generar [AAAA-MM-DD]  next week's plan (or the week of that Monday) and the push
                                     "plan listo"; a plan already made is kept and only the push
                                     is sent again
    homelab-plan rehacer [AAAA-MM-DD]  make that plan again on purpose (e.g. after changing the profile)
    homelab-plan normal              make next week's plan again, ignoring a signal (cautious week)
    homelab-plan --timer             what the Sunday timer runs: next week's plan (unless already
                                     made), then at 20:00 the push (fixed text)

Plans: ~/training/plans/<monday>.md (to read) and .json (the figures, used by
the next week's plan). The plan is built and checked by the code; the model
only writes explanations. Never sent to the watch or to Garmin.
"""
import datetime as dt
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import pipeline as P  # noqa: E402
import energy  # noqa: E402

sys.path.insert(0, C.COACH_DIR)
from coach import plan as plan_mod  # noqa: E402  (pure code, standard library only)

DELIVER_AT = dt.time(20, 0)
PLAN_TEXT = ("Entrenamiento", "Plan de la semana listo: homelab-plan")
PLAN_CONTENT_TITLE = "Plan de la semana"


def content_opt_in(conf):
    """COACH_NTFY_PLAN_CONTENT=yes in agent.conf: also send the plan itself.
    Off by default: it sends training data to the ntfy server (decision 0037)."""
    return conf.get("COACH_NTFY_PLAN_CONTENT", "").lower() in ("yes", "si", "sí", "true", "1")


def next_monday(today):
    return today + dt.timedelta(days=7 - today.weekday())


def latest(upto):
    """Path of the newest plan whose Monday is not after `upto`."""
    if not os.path.isdir(C.PLANS):
        return None
    names = sorted(n for n in os.listdir(C.PLANS) if n.endswith(".md") and n[:10] <= upto.isoformat())
    return os.path.join(C.PLANS, names[-1]) if names else None


def plan_path(monday):
    return os.path.join(C.PLANS, monday.isoformat() + ".md")


def existing(monday):
    """The saved plan of that week, or None."""
    p = plan_path(monday)
    if not (os.path.isfile(p) and os.path.isfile(p[:-3] + ".json")):
        return None
    with open(p[:-3] + ".json", encoding="utf-8") as f:
        return p, json.load(f)


def generate(conf, monday, normal=False):
    if not os.path.isfile(C.PROFILE):
        raise C.Failure(f"no athlete profile at {C.PROFILE}")
    with C.Lock():
        token = energy.start()
        with C.Model(conf):
            out = C.agent(conf, "plan", monday.isoformat(), *(["normal"] if normal else []))
        energy.record(energy.stop("plan", token))
    base = os.path.join(C.PLANS, monday.isoformat())
    C.write_private(base + ".json", json.dumps(out["plan"], ensure_ascii=False, indent=1))
    C.write_private(base + ".md", out["markdown"])
    return base + ".md", out["plan"]


def push(conf, plan=None):
    """The fixed-text push and, only if opted in, the plan as text."""
    if not conf.get("COACH_NTFY_URL"):
        return False
    try:
        P.post(conf["COACH_NTFY_URL"], *PLAN_TEXT)
        if plan is not None and content_opt_in(conf):
            P.post(conf["COACH_NTFY_URL"], PLAN_CONTENT_TITLE, plan_mod.phone_text(plan))
        return True
    except (OSError, C.Failure) as e:
        print(f"push not sent: {e}", file=sys.stderr)
        return False


def main(argv):
    today = dt.date.today()
    if not argv:
        path = latest(next_monday(today))
        if not path:
            print("Aún no hay ningún plan. Genera el de la semana que viene: homelab-plan generar")
            return 1
        with open(path, encoding="utf-8") as f:
            print(f.read())
        return 0
    conf = C.read_conf()
    C.ensure_dirs()
    if argv[0] in ("generar", "rehacer", "normal") and len(argv) <= 2:
        monday = next_monday(today)
        if len(argv) == 2:
            monday = dt.date.fromisoformat(argv[1])
            if monday.weekday() != 0:
                raise C.Failure("la fecha tiene que ser un lunes")
        saved = existing(monday) if argv[0] == "generar" else None
        if saved:
            path, plan = saved
            print(f"El plan de esa semana ya está hecho: {path} (no se genera de nuevo; "
                  "'homelab-plan rehacer' lo rehace)")
        else:
            print("· preparando el plan (1-2 min)…", file=sys.stderr)
            path, plan = generate(conf, monday, normal=argv[0] == "normal")
            print(f"Plan escrito: {path}")
        if push(conf, plan):
            print("Aviso enviado a tu tema de ntfy" + (", con el plan." if content_opt_in(conf) else "."))
        if plan["cautious"]:
            print("⚠ Semana prudente por: " + "; ".join(plan["signal_reasons"]) +
                  ". Si te encuentras bien: homelab-plan normal")
        return 0
    if argv == ["--timer"]:
        monday = next_monday(today)
        saved = existing(monday)
        if saved:
            plan = saved[1]
            print(f"plan already made: {plan_path(monday)}")
        else:
            path, plan = generate(conf, monday)
            print(f"plan written: {path}")
        now = dt.datetime.now()
        deliver = dt.datetime.combine(now.date(), DELIVER_AT)
        if now < deliver:
            time.sleep((deliver - now).total_seconds())
        push(conf, plan)
        return 0
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (C.Failure, ValueError) as e:
        print(f"homelab-plan: {e}", file=sys.stderr)
        sys.exit(1)
