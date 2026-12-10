#!/usr/bin/env bash
# Smoke test for T1 (reachability), T2 (container cooperation) and T3 (persistence).
# Usage:  BASE_URL=http://<ec2-public-ip>:8000 ./tests/smoke.sh [--recreate]
#         --recreate also runs `docker compose down` + `up -d` (run it on the host that has the stack)
# Expected: every line prints PASS; exit code 0. Uses synthetic data only.
set -euo pipefail
BASE_URL="${BASE_URL:-http://localhost:8000}"
TAG="SMOKE-$(date +%s)"
pass() { echo "PASS  $*"; }
fail() { echo "FAIL  $*"; exit 1; }

curl -fsS "$BASE_URL/health" | grep -q '"status":"ok"' && pass "T1/T2 health endpoint reports app + db up" || fail "health"

code=$(curl -s -o /dev/null -w '%{http_code}' -F "title=$TAG wallet" -F status=lost -F category="ID card" \
  -F building=Library -F description="synthetic test record" -F contact=test@example.com "$BASE_URL/report")
[[ "$code" == "302" ]] && pass "T1 report created (HTTP 302 redirect)" || fail "create returned HTTP $code"

curl -fsS "$BASE_URL/api/items?q=$TAG" | grep -q "$TAG" && pass "T1 report found through search" || fail "search"

if [[ "${1:-}" == "--recreate" ]]; then
  docker compose ps
  docker compose down            # removes containers, keeps the bind-mounted database files
  docker compose up -d
  for i in $(seq 1 30); do curl -fsS "$BASE_URL/health" >/dev/null 2>&1 && break; sleep 2; done
  curl -fsS "$BASE_URL/api/items?q=$TAG" | grep -q "$TAG" && pass "T3 record survived container recreation" || fail "persistence"
fi
