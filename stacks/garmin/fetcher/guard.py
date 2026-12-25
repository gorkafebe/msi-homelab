"""Run the pinned upstream fetcher with limits it does not have by itself.

    python -I guard.py <path to garmin_fetch.py>     run it
    python -I guard.py --check                       only check the settings

The upstream file is executed unmodified. What this adds, and why:

  * Settings are checked first. Upstream ignores an unknown name in
    FETCH_SELECTION without a word; here it stops before any request.
  * Every HTTP request to Garmin is counted where it is really sent (API calls,
    retries inside the library, token refreshes). At GARMIN_DAILY_CALL_BUDGET
    per UTC day it stops. The count is kept next to the tokens, so a restart
    does not reset it.
  * Requests are at least GARMIN_MIN_CALL_INTERVAL_SECONDS apart.
  * The first 429 or 427, a refused token refresh, a 401 that survives a
    refresh, or three 403 in a row stop it. Upstream waits 30 minutes after a
    429 and tries again, without end.
  * Automatic catch-up covers at most GARMIN_MAX_CATCHUP_DAYS, newest first.
    Upstream asks for every day since the newest point in the database, which
    after weeks without a sync is hundreds of requests at once.
  * A manual block longer than GARMIN_MAX_BULK_DAYS is refused.

It stops by raising SystemExit, which upstream's `except Exception` blocks do
not catch. The reason goes to REASON_FILE for the wrapper, which then holds.
A limit or a refusal also writes the hold marker next to the tokens, with the
earliest time to try again. While the marker exists nothing runs, neither the
normal fetcher nor a manual block of history; a person removes it.
Exit codes: 78 = settings, 75 = stopped by a limit or a refusal.
"""
import ast
import datetime
import json
import os
import re
import sys
import time

EXIT_CONFIG, EXIT_STOP = 78, 75
MARKER = "fetcher.hold"
REFUSAL_WAIT_HOURS = 48
REASON_FILE = os.environ.get("GUARD_REASON_FILE", "/tmp/guard-reason")  # noqa: S108 - private tmpfs
STATUS_FILE = os.environ.get("GUARD_STATUS_FILE", "/tmp/guard-status.json")  # noqa: S108

# Names daily_fetch_write() knows in the pinned commit, with the requests each
# one costs per day fetched (docs/GARMIN.md, "What it costs in requests").
KNOWN = {
    "daily_avg": 1, "sleep": 1, "steps": 1, "heartrate": 1, "stress": 2, "breathing": 1, "hrv": 1,
    "fitness_age": 1, "vo2": 1, "race_prediction": 1, "body_composition": 1, "lactate_threshold": 2,
    "training_status": 1, "training_readiness": 1, "hill_score": 1, "endurance_score": 1,
    "blood_pressure": 1, "hydration": 1, "activity": 1, "solar_intensity": 1, "lifestyle": 1, "gear": 2,
    # Not a request of its own: extra fields from activity files already downloaded.
    "cycling_dynamics": 0,
}

# name: (default, minimum, maximum)
NUMBERS = {
    "UPDATE_INTERVAL_SECONDS": (1800, 300, 86400),
    "RATE_LIMIT_CALLS_SECONDS": (10, 0, 3600),
    "GARMIN_MIN_CALL_INTERVAL_SECONDS": (1, 0, 60),
    "GARMIN_DAILY_CALL_BUDGET": (1000, 1, 20000),
    "GARMIN_MAX_CATCHUP_DAYS": (7, 1, 366),
    "GARMIN_MAX_BULK_DAYS": (14, 1, 366),
}


class ConfigError(Exception):
    """A setting that must be fixed by a person before anything runs."""


def read_config(env):
    """Checked settings from an environment mapping, or ConfigError."""
    raw = env.get("FETCH_SELECTION", "")
    if not raw:
        raise ConfigError("FETCH_SELECTION is empty: choose a profile (stacks/garmin/profiles/)")
    names = raw.split(",")
    unknown = [n for n in names if n not in KNOWN]
    if unknown:
        raise ConfigError("unknown name(s) in FETCH_SELECTION: " + ", ".join(repr(n) for n in unknown))
    if len(set(names)) != len(names):
        raise ConfigError("a name is repeated in FETCH_SELECTION")
    if "heartrate" not in names:
        # Upstream reads the newest HeartRateIntraday point to know where it stopped.
        raise ConfigError("FETCH_SELECTION must include heartrate (it marks where the last run stopped)")
    config = {"selection": names, "calls_per_day_fetched": sum(KNOWN[n] for n in names)}
    for name, (default, low, high) in NUMBERS.items():
        text = env.get(name) or str(default)
        if not re.fullmatch(r"[0-9]{1,6}", text) or not low <= int(text) <= high:
            raise ConfigError(f"{name} must be a whole number from {low} to {high}")
        config[name] = int(text)
    start = env.get("MANUAL_START_DATE")
    if start:
        try:
            first = datetime.date.fromisoformat(start)
            last = datetime.date.fromisoformat(env.get("MANUAL_END_DATE") or datetime.date.today().isoformat())
        except ValueError:
            raise ConfigError("MANUAL_START_DATE and MANUAL_END_DATE must be YYYY-MM-DD") from None
        days = (last - first).days + 1
        if days < 1:
            raise ConfigError("MANUAL_END_DATE is before MANUAL_START_DATE")
        if days > config["GARMIN_MAX_BULK_DAYS"]:
            raise ConfigError(f"the manual block has {days} days; the limit is "
                              f"{config['GARMIN_MAX_BULK_DAYS']} (GARMIN_MAX_BULK_DAYS): use smaller blocks")
        config["manual_days"] = days
    return config


def log(text):
    print(f"garmin-fetch-guard: {text}", flush=True)


def token_dir():
    return os.environ.get("TOKEN_DIR", "/home/appuser/.garminconnect")


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc)


def stop(reason, code=EXIT_STOP, not_before=None):
    """Say why, leave the reason for the wrapper (and the marker, for EXIT_STOP), and end."""
    log(f"STOP: {reason}")
    if code == EXIT_STOP:
        not_before = not_before or utc_now() + datetime.timedelta(hours=REFUSAL_WAIT_HOURS)
        stamp = "%Y-%m-%dT%H:%M:%SZ"
        reason += f"; not before {not_before.strftime(stamp)}"
        try:
            fd = os.open(os.path.join(token_dir(), MARKER), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(f"stopped={utc_now().strftime(stamp)} exit_code={code} reason={reason}\n")
        except OSError as err:
            log(f"could not write the hold marker ({type(err).__name__})")
    try:
        with open(REASON_FILE, "w", encoding="utf-8") as f:
            f.write(reason + "\n")
    except OSError:
        pass
    raise SystemExit(code)


class Budget:
    """Requests sent per UTC day, kept in a small file next to the tokens."""

    def __init__(self, path, limit, today=lambda: utc_now().date().isoformat()):
        self.path, self.limit, self.today = path, limit, today
        self.day, self.count = today(), 0
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if data["day"] == self.day:
                self.count = int(data["count"])
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError):
            log("the request count could not be read; starting from 0")

    def spend(self):
        """Count one request BEFORE it is sent; stop if none is left."""
        day = self.today()
        if day != self.day:
            self.day, self.count = day, 0
        if self.count >= self.limit:
            midnight = datetime.datetime.fromisoformat(self.day + "T00:00:00+00:00") + datetime.timedelta(days=1)
            stop(f"budget: {self.count} requests to Garmin today (UTC), the limit is {self.limit}", not_before=midnight)
        self.count += 1
        data = {"day": self.day, "count": self.count, "limit": self.limit}
        for path in (self.path, STATUS_FILE):
            tmp = path + ".tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f)
                os.replace(tmp, path)
            except OSError as err:
                if path == self.path:
                    # Without the file a restart loop would never reach the limit.
                    stop(f"the request count cannot be saved ({type(err).__name__})")


class Gate:
    """Passes every request to Garmin through the budget, the pause and the refusal rules."""

    def __init__(self, budget, pause, clock=time.monotonic, sleep=time.sleep):
        self.budget, self.pause, self.clock, self.sleep = budget, pause, clock, sleep
        self.last = None
        self.unauthorized = self.forbidden = 0

    def before(self):
        if self.last is not None:
            wait = self.pause - (self.clock() - self.last)
            if wait > 0:
                self.sleep(wait)
        self.budget.spend()
        self.last = self.clock()

    def after(self, status, refresh=False):
        if status in (429, 427):
            stop(f"refused: Garmin answered HTTP {status} (rate limit or block)")
        if refresh and status in (400, 401, 403):
            stop(f"refused: Garmin rejected the token refresh (HTTP {status})")
        self.forbidden = self.forbidden + 1 if status == 403 else 0
        self.unauthorized = self.unauthorized + 1 if status == 401 else 0
        if self.forbidden >= 3:
            stop("refused: three HTTP 403 answers in a row")
        # The library answers a first 401 with one refresh and one more try.
        if self.unauthorized >= 2 and not refresh:
            stop("refused: HTTP 401 again after refreshing the token")

    def wrap(self, send, refresh=False):
        def guarded(*args, **kwargs):
            self.before()
            response = send(*args, **kwargs)
            unauthorized = self.unauthorized
            self.after(response.status_code, refresh)
            if refresh:
                self.unauthorized = unauthorized  # a refresh between two 401 does not break the pair
            return response
        return guarded


def install(gate):
    """Put the gate on the two places garminconnect sends requests from with stored tokens."""
    from garminconnect import client

    original = client.Client.__init__

    def init(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self._api_session.request = gate.wrap(self._api_session.request)
        self._http_post = gate.wrap(self._http_post, refresh=True)

    def no_login(self, *args, **kwargs):
        stop("a password login was about to start; only stored tokens are used here")

    client.Client.__init__ = init
    client.Client.login = no_login


def limited_days(original, limit, manual):
    """iter_days() that yields at most <limit> days, newest first, and says what it left out."""
    def iter_days(start_date, end_date):
        days = list(original(start_date, end_date))
        if not manual and len(days) > limit:
            log(f"catch-up limited to {limit} days: {days[-1]} to {days[limit]} NOT fetched "
                f"({len(days) - limit} days); load them in blocks (docs/GARMIN.md, 'Load older history')")
            days = days[:limit]
        yield from days
    return iter_days


def run(path, config):
    """Execute the upstream file, replacing iter_days() before its main block starts."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), path)
    is_main = [isinstance(n, ast.If) and ast.unparse(n.test) == "__name__ == '__main__'" for n in tree.body]
    if sum(is_main) != 1 or not is_main[-1]:
        stop("the upstream file does not end with its main block: review guard.py for this version", EXIT_CONFIG)
    space = {"__name__": "__main__", "__file__": path, "__builtins__": __builtins__}
    exec(compile(ast.Module(tree.body[:-1], []), path, "exec"), space)  # noqa: S102 - pinned upstream code
    if not callable(space.get("iter_days")):
        stop("iter_days() not found in the upstream file: review guard.py for this version", EXIT_CONFIG)
    space["iter_days"] = limited_days(space["iter_days"], config["GARMIN_MAX_CATCHUP_DAYS"], "manual_days" in config)
    exec(compile(ast.Module(tree.body[-1:], []), path, "exec"), space)  # noqa: S102


def main(argv):
    try:
        config = read_config(os.environ)
    except ConfigError as err:
        stop(f"configuration: {err}", EXIT_CONFIG)
    log(f"{len(config['selection'])} measurements, {config['calls_per_day_fetched']} requests per day fetched "
        f"plus activities; check every {config['UPDATE_INTERVAL_SECONDS']} s; "
        f"at most {config['GARMIN_DAILY_CALL_BUDGET']} requests per UTC day")
    if argv == ["--check"]:
        return 0
    # The checked values, so upstream's own defaults never apply.
    for name in NUMBERS:
        os.environ[name] = str(config[name])
    if os.path.exists(os.path.join(token_dir(), MARKER)):
        log(f"hold marker {MARKER} present: a previous run was stopped; nothing was requested")
        return EXIT_STOP
    budget = Budget(os.path.join(token_dir(), "api-calls.json"), config["GARMIN_DAILY_CALL_BUDGET"])
    install(Gate(budget, config["GARMIN_MIN_CALL_INTERVAL_SECONDS"]))
    run(argv[0], config)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
