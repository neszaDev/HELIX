#!/usr/bin/env bash
# Asserts the local Compose stack works end to end. Run after `docker compose up -d --wait`.
set -euo pipefail

fail() { echo "FAIL: $*" >&2; exit 1; }
check() { echo "ok: $*"; }

ready=$(curl -fsS http://localhost:8000/api/v1/health/ready) || fail "api readiness unreachable"
[[ "$ready" == *'"db":"ok"'* ]] || fail "api readiness: $ready"
check "api ready with db: $ready"

proxied=$(curl -fsS http://localhost:3000/api/v1/health) || fail "web rewrite unreachable"
[[ "$proxied" == '{"status":"ok"}' ]] || fail "rewrite returned: $proxied"
check "web /api rewrite reaches api"

page=$(curl -fsS http://localhost:3000/) || fail "web page unreachable"
[[ "$page" == *"HELIX AI"* ]] || fail "page missing product name"
[[ "$page" == *"Ready"* ]] || fail "page does not show ready status"
check "web page renders live status"

ext=$(docker compose exec -T db psql -U helix -d helix -Atc \
  "select string_agg(extname, ',' order by extname) from pg_extension") || fail "psql failed"
[[ "$ext" == *citext* && "$ext" == *vector* ]] || fail "extensions: $ext"
check "db extensions: $ext"

echo "SMOKE PASSED"
