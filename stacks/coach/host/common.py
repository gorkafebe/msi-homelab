"""Shared by the host-side scripts (system Python 3.12+, standard library only).

The host side is the only part of the agent with a network: it sends the
fixed-text ntfy pushes. It never sends anything the model wrote, and no
figure from the data. Everything that reads the data or runs the model is
in containers with no network (coach/).
"""
import fcntl
import json
import os
import subprocess
import tempfile
import time

HOME = os.path.expanduser("~")
CONF = os.environ.get("COACH_CONF", os.path.join(HOME, ".config/homelab/agent.conf"))
STATE_DIR = os.path.join(os.environ.get("XDG_STATE_HOME", os.path.join(HOME, ".local/state")), "homelab-coach")
TRAINING = os.environ.get("COACH_TRAINING_DIR", os.path.join(HOME, "training"))
STATE_FILE = os.path.join(TRAINING, "state.json")
PROFILE = os.environ.get("COACH_PROFILE", os.path.join(HOME, ".config/homelab/athlete.toml"))
PLANS = os.path.join(TRAINING, "plans")
MANUAL_LOG = os.path.join(TRAINING, "log.jsonl")
COACH_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # stacks/coach

LLAMA_IMAGE = ("ghcr.io/ggml-org/llama.cpp:server-b12464"
               "@sha256:5b43086e3ba7ea5794d72904654f6cd41224a9b1c6ac0398f4940ee380d30f23")
PYTHON_IMAGE = ("python:3.14.2-alpine3.23"
                "@sha256:31da4cb527055e4e3d7e9e006dffe9329f84ebea79eaca0a1f1c27ce61e40ca5")

# Keys the host may read. INFLUXDB_READ_PASSWORD is not one of them: only
# the agent's container reads it.
HOST_KEYS = ("COACH_MODEL", "COACH_MODELS_DIR", "COACH_THREADS", "COACH_TZ", "COACH_INFLUX_VOLUME",
             "COACH_NTFY_URL", "COACH_NTFY_PLAN_CONTENT")


class Failure(Exception):
    pass


def read_conf(path=CONF):
    st = os.stat(path)
    if st.st_mode & 0o077:
        raise Failure(f"{path} must be mode 600")
    conf = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = (x.strip() for x in line.split("=", 1))
                if k in HOST_KEYS:
                    conf[k] = v.strip("'\"")
    conf.setdefault("COACH_MODELS_DIR", os.path.join(HOME, "llm/models"))
    conf["COACH_THREADS"] = conf.get("COACH_THREADS") or "6"
    if not conf.get("COACH_TZ"):
        try:
            conf["COACH_TZ"] = subprocess.run(["timedatectl", "show", "-p", "Timezone", "--value"],
                                              capture_output=True, text=True, check=True).stdout.strip() or "UTC"
        except (OSError, subprocess.CalledProcessError):
            conf["COACH_TZ"] = "UTC"
    if not conf["COACH_THREADS"].isdigit():
        raise Failure("COACH_THREADS must be a number")
    return conf


def ensure_dirs():
    old = os.umask(0o077)
    try:
        for d in (os.path.join(STATE_DIR, "run"), os.path.join(STATE_DIR, "cache"),
                  os.path.join(TRAINING, "ask"), os.path.join(TRAINING, "logs"),
                  os.path.join(TRAINING, "analyses"), PLANS):
            os.makedirs(d, exist_ok=True)
        if not os.path.exists(MANUAL_LOG):
            open(MANUAL_LOG, "a").close()
    finally:
        os.umask(old)


class Lock:
    """The same lock file as homelab-ask: one model at a time."""
    def __init__(self, wait=900):
        self.wait = wait

    def __enter__(self):
        os.makedirs(STATE_DIR, exist_ok=True)
        self.f = open(os.path.join(STATE_DIR, "lock"), "w")
        deadline = time.time() + self.wait
        while True:
            try:
                fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except BlockingIOError:
                if time.time() > deadline:
                    raise Failure("another agent job is still running")
                time.sleep(2)

    def __exit__(self, *exc):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def write_private(path, text):
    """Atomic write, mode 600."""
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


class Model:
    """llama-server in a container with no network, on a Unix socket."""
    def __init__(self, conf):
        self.conf = conf
        self.name = f"homelab-llm-{os.getpid()}"

    def __enter__(self):
        c = self.conf
        model = os.path.join(c["COACH_MODELS_DIR"], c.get("COACH_MODEL", ""))
        if not c.get("COACH_MODEL") or not os.path.isfile(model):
            raise Failure(f"model file not found: {model}")
        sock = os.path.join(STATE_DIR, "run", "llama.sock")
        if os.path.exists(sock):
            os.remove(sock)
        uid = f"{os.getuid()}:{os.getgid()}"
        subprocess.run(["docker", "run", "-d", "--name", self.name, "--network", "none", "--read-only",
                        "--user", uid, "-v", f"{c['COACH_MODELS_DIR']}:/models:ro",
                        "-v", f"{STATE_DIR}/run:/llm", "-v", f"{STATE_DIR}/cache:/cache",
                        "--entrypoint", "/app/llama", LLAMA_IMAGE, "serve", "-m", f"/models/{c['COACH_MODEL']}",
                        "--host", "/llm/llama.sock", "-t", c["COACH_THREADS"], "-c", "16384", "--no-webui",
                        "--reasoning", "off", "--slot-save-path", "/cache", "--cache-ram", "256"],
                       check=True, capture_output=True)
        for _ in range(300):
            ok = subprocess.run(["docker", "exec", self.name, "curl", "-sf", "--unix-socket", "/llm/llama.sock",
                                 "http://x/health"], capture_output=True).returncode == 0
            if ok:
                return self
            time.sleep(0.2)
        raise Failure("the model server did not start")

    def __exit__(self, *exc):
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True)


def agent(conf, *args):
    """Run coach.cli in its container (no network, read-only); return its JSON."""
    volume = conf.get("COACH_INFLUX_VOLUME", "")
    if not volume or subprocess.run(["docker", "volume", "inspect", volume], capture_output=True).returncode:
        raise Failure("COACH_INFLUX_VOLUME is not an existing volume")
    env = dict(os.environ, COACH_MODEL=conf.get("COACH_MODEL", ""), COACH_TZ=conf["COACH_TZ"])
    uid = f"{os.getuid()}:{os.getgid()}"
    profile = ["-v", f"{PROFILE}:/run/secrets/athlete.toml:ro"] if os.path.isfile(PROFILE) else []
    r = subprocess.run(["docker", "run", "--rm", "--network", "none", "--read-only", "--user", uid, *profile,
                        "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "PYTHONPATH=/app", "-e", "COACH_MODEL",
                        "-e", "COACH_TZ", "-v", f"{COACH_DIR}:/app:ro", "-v", f"{CONF}:/run/secrets/agent.conf:ro",
                        "-v", f"{volume}:/influx:ro", "-v", f"{STATE_DIR}/run:/llm",
                        "-v", f"{TRAINING}:/training:ro", "-w", "/app", PYTHON_IMAGE,
                        "python3", "-m", "coach.cli", *args],
                       capture_output=True, text=True, env=env)
    if r.returncode:
        raise Failure(f"agent {args[0]} failed: {r.stderr.strip()[-500:]}")
    return json.loads(r.stdout)
