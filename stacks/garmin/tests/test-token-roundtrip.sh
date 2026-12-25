#!/bin/sh
# The login image and the fetcher image carry different garminconnect versions
# and share one token file. This checks, with INVENTED tokens and no network,
# that each version loads what the other one saves, using the library's own
# dump() and load().
#
#   stacks/garmin/tests/test-token-roundtrip.sh      (make garmin-test)
#
# Every step runs as uid 1000 (the containers' user) and again as uid 1001
# (GitHub's runners); the folders are prepared by a helper container, so the
# result does not depend on who runs the test.
#
# What this cannot show: that Garmin accepts a token. That was seen once on a
# real server (docs/GARMIN.md, "Token compatibility").
#
# ok() and ko() always succeed, so "test && ok || ko" is a safe if/else here.
# shellcheck disable=SC2015
set -eu

LOGIN_IMAGE=${LOGIN_IMAGE:-msi-homelab/garmin-login:0.3.20}
FETCH_IMAGE=${FETCH_IMAGE:-msi-homelab/garmin-fetch:2e9ecadb-g1}
HELPER_IMAGE="busybox:1.37.0@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec"
work=$(mktemp -d)
fails=0
ok() { printf 'PASS %s\n' "$*"; }
ko() { printf 'FAIL %s\n' "$*"; fails=$((fails + 1)); }
helper() { docker run --rm --network none -v "$work:/w" "$HELPER_IMAGE" sh -c "$1"; }
trap 'helper "rm -rf /w/*" >/dev/null 2>&1 || true; rm -rf "$work"' EXIT INT TERM

# A JWT-looking access token (signed-looking header, expiry in 2100). Not real.
code='
import base64, json, os, stat, sys
from importlib.metadata import version
from garminconnect.client import Client

def part(data):
    return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")

fake = {"di_token": ".".join([part({"alg": "RS256", "typ": "JWT"}), part({"exp": 4102444800, "client_id": "FAKE"}), "fake"]),
        "di_refresh_token": "fake-refresh", "di_client_id": "FAKE_CLIENT"}
client = Client()
path = "/tokens"
if sys.argv[1] == "save":
    for key, value in fake.items():
        setattr(client, key, value)
    client.dump(path)
else:
    client.load(path)
    assert {k: getattr(client, k) for k in fake} == fake, "values changed"
    assert client.is_authenticated and not client._token_expires_soon(), "not usable"
    if sys.argv[1] == "resave":  # what the fetcher does after refreshing a token
        client.dump(path)
file = os.path.join(path, "garmin_tokens.json")
assert os.listdir(path) == ["garmin_tokens.json"], "unexpected files"
assert stat.S_IMODE(os.stat(file).st_mode) == 0o600, "mode"
print(version("garminconnect"))
'

# step <image> <uid> <save|load|resave>: prints the library version
step() {
  docker run --rm --network none --read-only --cap-drop ALL --tmpfs /tmp --user "$2:$2" \
    -v "$work/t$2:/tokens" --entrypoint python "$1" -I -c "$code" "$3" 2>&1
}

for uid in 1000 1001; do
  for pair in "login fetch" "fetch login"; do
    helper "rm -rf /w/t$uid && mkdir /w/t$uid && chown $uid:$uid /w/t$uid && chmod 700 /w/t$uid"
    if [ "$pair" = "login fetch" ]; then from=$LOGIN_IMAGE; to=$FETCH_IMAGE; else from=$FETCH_IMAGE; to=$LOGIN_IMAGE; fi
    a=$(step "$from" "$uid" save) && b=$(step "$to" "$uid" resave) && c=$(step "$from" "$uid" load) \
      && ok "uid $uid: $a saves, $b loads and saves again, $c loads" || ko "uid $uid ($pair): ${a:-} ${b:-} ${c:-}"
  done
done

if [ "$fails" -ne 0 ]; then echo "TOKEN TESTS FAILED ($fails)"; exit 1; fi
echo "TOKEN TESTS OK"
