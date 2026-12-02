"""Run the upstream fetcher for the wrapper (wrapper.sh), unchanged otherwise.

    python -I runner.py <tail file> <command> [args...]

- Every line the fetcher prints goes to stdout as before (docker logs).
- The last 200 lines are kept in memory only and written to <tail file>
  when the fetcher exits, so the wrapper can tell a network failure from
  anything else. Nothing grows on disk while the fetcher runs.
- SIGTERM/SIGINT are passed on to the fetcher; the exit code is the
  fetcher's (128 + signal number if a signal ended it).
- stdin stays closed: the fetcher can never read a password.
"""
import collections
import signal
import subprocess
import sys

KEEP = 200


def main(argv):
    tail_file, cmd = argv[0], argv[1:]
    child = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, errors="replace", bufsize=1)

    def forward(signum, _frame):
        child.send_signal(signum)
    signal.signal(signal.SIGTERM, forward)
    signal.signal(signal.SIGINT, forward)

    last = collections.deque(maxlen=KEEP)
    for line in child.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
        last.append(line)
    rc = child.wait()
    try:
        with open(tail_file, "w", encoding="utf-8") as f:
            f.writelines(last)
    except OSError:
        pass
    return rc if rc >= 0 else 128 - rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
