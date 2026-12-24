#!/bin/bash
# Start a throwaway KNARIS stack (Python API + Node gateway, synthetic data) for self-tests and load tests.
# Usage: tools/devstack.sh start|stop   (gateway on :18080, password knaris-test-pass)
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; RUN="${KNARIS_RUN_DIR:-/tmp/knaris-devstack}"; mkdir -p "$RUN"
case "$1" in
start)
  export SECRET_KEY="devstack-secret-key-0123456789abcdef0123" GATEWAY_KEY="devstack-gw-key-0123456789" ADMIN_PASSWORD="knaris-test-pass" REQUIRE_MFA=0 \
         DATABASE_URL="sqlite:///$RUN/dev.db" WEB_DIR=/nonexistent PUBLIC_RATE="${PUBLIC_RATE:-100000}" LOGIN_RATE="${LOGIN_RATE:-30}"
  rm -f "$RUN/dev.db"
  (cd "$ROOT/services/api" && PORT=18081 nohup python3 -m app >"$RUN/api.log" 2>&1 & echo $! >"$RUN/api.pid")
  (cd "$ROOT/services/gateway" && PORT=18080 UPSTREAM_URL=http://127.0.0.1:18081 RATE_LIMIT="${GW_RATE:-100000}" nohup node server.js >"$RUN/gw.log" 2>&1 & echo $! >"$RUN/gw.pid")
  for i in $(seq 1 120); do curl -fs http://127.0.0.1:18080/api/v1/health >/dev/null 2>&1 && { echo "stack up on :18080"; exit 0; }; sleep 0.5; done
  echo "stack failed to start"; tail -5 "$RUN/api.log" "$RUN/gw.log"; exit 1;;
stop) kill "$(cat "$RUN/api.pid")" "$(cat "$RUN/gw.pid")" 2>/dev/null; echo stopped;;
*) echo "usage: $0 start|stop"; exit 2;;
esac
