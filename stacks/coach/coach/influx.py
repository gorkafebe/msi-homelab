"""A minimal, read-only InfluxDB 1.x client (standard library only).

- Only SELECT and SHOW statements; anything else is refused before it is sent.
- One statement per call (no ';').
- Every request has a time limit, and results above a row cap are refused
  rather than silently cut.
- The password goes in an Authorization header, never in the URL, so it
  cannot end up in a log line.
- Talks to http://127.0.0.1:<port> or to a Unix socket (unix:///path.sock).
- Every query is logged: time, duration, rows and the statement text. The
  statements are built by coach.tools from fixed templates, so they hold
  dates and activity ids, never health values.
"""
import base64
import http.client
import json
import socket
import time
import urllib.parse

DEFAULT_TIMEOUT = 10.0
DEFAULT_MAX_ROWS = 5000


class QueryError(Exception):
    """The query was refused, failed, or returned too many rows."""


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self._path = path

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(self.timeout)
        s.connect(self._path)
        self.sock = s


class InfluxReader:
    def __init__(self, url, user, password, database="GarminStats",
                 timeout=DEFAULT_TIMEOUT, max_rows=DEFAULT_MAX_ROWS, log=None):
        u = urllib.parse.urlsplit(url)
        if u.scheme == "unix":
            self._conn = lambda: _UnixHTTPConnection(u.path, timeout)
        elif u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost", "::1"):
            self._conn = lambda: http.client.HTTPConnection(u.hostname, u.port or 8086, timeout=timeout)
        else:
            raise ValueError("only unix:///path or http://127.0.0.1:<port> are allowed")
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        self._headers = {"Authorization": f"Basic {token}", "Accept": "application/json"}
        self.database = database
        self.max_rows = max_rows
        self._log = log  # callable(dict) or None

    def query(self, statement):
        """Run one SELECT/SHOW; return {measurement: [row dicts]}."""
        s = statement.strip()
        if ";" in s or s.split(None, 1)[0].upper() not in ("SELECT", "SHOW"):
            raise QueryError("only single SELECT or SHOW statements are allowed")
        params = urllib.parse.urlencode({"db": self.database, "q": s, "epoch": "s"})
        t0 = time.monotonic()
        rows_total, error = 0, None
        try:
            conn = self._conn()
            try:
                conn.request("GET", "/query?" + params, headers=self._headers)
                resp = conn.getresponse()
                body = resp.read()
            finally:
                conn.close()
            if resp.status != 200:
                try:
                    detail = json.loads(body).get("error", "")
                except ValueError:
                    detail = ""
                raise QueryError(f"InfluxDB answered HTTP {resp.status} {detail}".strip())
            data = json.loads(body)
            out = {}
            for result in data.get("results", []):
                if "error" in result:
                    raise QueryError(f"InfluxDB error: {result['error']}")
                for series in result.get("series", []):
                    cols = series["columns"]
                    rows = [dict(zip(cols, v)) for v in series.get("values", [])]
                    for r in rows:
                        r.update(series.get("tags") or {})
                    out.setdefault(series["name"], []).extend(rows)
                    rows_total += len(rows)
            if rows_total > self.max_rows:
                raise QueryError(f"{rows_total} rows, more than the limit of {self.max_rows}")
            return out
        except (OSError, http.client.HTTPException, ValueError) as e:
            error = f"{type(e).__name__}: {e}"
            raise QueryError(f"query failed: {error}") from e
        except QueryError as e:
            error = str(e)
            raise
        finally:
            if self._log:
                self._log({"ts": round(time.time()), "ms": round((time.monotonic() - t0) * 1000),
                           "rows": rows_total, "query": s, "error": error})
