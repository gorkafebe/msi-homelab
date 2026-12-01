#!/bin/sh
# Tests of the coach tools: offline unit tests, then the tools against a
# throwaway InfluxDB. Nothing here has a network: InfluxDB and the tests run
# with --network none and talk through a Unix socket in a temporary volume.
# The data are invented (tests/fixture.py); InfluxDB keeps them in RAM.
#
#   stacks/coach/tests/run.sh          (or: make coach-test)
set -eu

here="$(cd "$(dirname "$0")/.." && pwd)"
INFLUX_IMAGE=influxdb:1.11.8@sha256:300a2bb2fd9d66c476c4bd7ca3ce6135d485151cce19b605ef7ab2a000fa1845
PYTHON_IMAGE=python:3.14.2-alpine3.23@sha256:31da4cb527055e4e3d7e9e006dffe9329f84ebea79eaca0a1f1c27ce61e40ca5

run_python() {
    docker run --rm --network none --read-only --tmpfs /tmp --user 1000:1000 \
        -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONPATH=/app:/app/tests:/app/host \
        -v "$here:/app:ro" -w /app "$@"
}

echo "== unit tests (no InfluxDB)"
run_python "$PYTHON_IMAGE" python3 -m unittest -q tests.test_metrics tests.test_agent tests.test_host tests.test_plan

name="coach-test-$$"
vol="coach-test-sock-$$"
cleanup() { docker rm -f "$name" >/dev/null 2>&1 || true; docker volume rm "$vol" >/dev/null 2>&1 || true; }
trap cleanup EXIT INT TERM

# Random passwords for this run only; passed through the environment, never printed.
COACH_TEST_ADMIN_PASSWORD="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
COACH_TEST_READ_PASSWORD="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
export COACH_TEST_ADMIN_PASSWORD COACH_TEST_READ_PASSWORD

docker volume create "$vol" >/dev/null
# InfluxDB runs as uid 1500: let it create its socket in the volume.
docker run --rm --network none --user 0 -v "$vol:/sock" --entrypoint chown "$INFLUX_IMAGE" 1500:1500 /sock

echo "== tools against a throwaway InfluxDB (unix socket, auth on, no network)"
INFLUXDB_ADMIN_PASSWORD="$COACH_TEST_ADMIN_PASSWORD" INFLUXDB_READ_USER_PASSWORD="$COACH_TEST_READ_PASSWORD" \
docker run -d --name "$name" --network none \
    --tmpfs /var/lib/influxdb:uid=1500,gid=1500 -v "$vol:/sock" \
    -e INFLUXDB_HTTP_AUTH_ENABLED=true -e INFLUXDB_REPORTING_DISABLED=true \
    -e INFLUXDB_HTTP_LOG_ENABLED=false \
    -e INFLUXDB_HTTP_UNIX_SOCKET_ENABLED=true -e INFLUXDB_HTTP_BIND_SOCKET=/sock/influxdb.sock \
    -e INFLUXDB_DB=GarminStats -e INFLUXDB_ADMIN_USER=admin \
    -e INFLUXDB_ADMIN_PASSWORD \
    -e INFLUXDB_READ_USER=reader -e INFLUXDB_READ_USER_PASSWORD \
    "$INFLUX_IMAGE" >/dev/null

run_python -v "$vol:/sock" -e COACH_TEST_ADMIN_PASSWORD -e COACH_TEST_READ_PASSWORD \
    "$PYTHON_IMAGE" python3 -m unittest -q tests.test_tools

echo "COACH TESTS OK"
