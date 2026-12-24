#!/usr/bin/env bash
# The devagent e2e gate (finding N8a): migrates and seeds the sandbox's throwaway Postgres, records
# the showcase, runs the API and the standalone web build of this worktree, then Playwright.
# Everything runs in one gate container whose network holds only that Postgres: no Docker, no
# host, no developer stack. It refuses to run anywhere else.
set -euo pipefail

fail() { echo "e2e_sandbox: $*" >&2; exit 1; }
[[ "${DEVAGENT_SANDBOX:-}" == 1 && -f /.dockerenv ]] || fail "runs only inside the devagent sandbox"
[[ -n "${TEST_PG:-}" ]] || fail "TEST_PG is not set (the sandbox's postgres service sets it)"

export DATABASE_URL="$TEST_PG/helix" LLM_PROVIDER=fake
export E2E_TARGET=sandbox E2E_DATABASE_URL="${TEST_PG/+psycopg/}/helix" WEB_URL=http://localhost:3000
root=$PWD
pids=()
trap 'kill "${pids[@]}" 2>/dev/null || true' EXIT

wait_for() {  # url, seconds
  python3 - "$1" "$2" <<'PY' || fail "$1 did not come up"
import sys, time, urllib.request
for _ in range(int(sys.argv[2])):
    try:
        urllib.request.urlopen(sys.argv[1], timeout=2)
        sys.exit(0)
    except OSError:
        time.sleep(1)
sys.exit(1)
PY
}

cd "$root/api"
alembic upgrade head
python -m app.cli.seed
python -m app.cli.record_showcase >/dev/null
uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log &
pids+=($!)
wait_for http://127.0.0.1:8000/api/v1/health 60

cd "$root"
/opt/fonts/with-fonts env API_ORIGIN=http://localhost:8000 pnpm build
rm -rf .next/standalone/.next/static .next/standalone/public
cp -r .next/static .next/standalone/.next/static
[[ ! -d public ]] || cp -r public .next/standalone/public
PORT=3000 HOSTNAME=127.0.0.1 API_ORIGIN=http://localhost:8000 NODE_ENV=production \
  node .next/standalone/server.js &
pids+=($!)
wait_for http://127.0.0.1:3000/ 60

pnpm e2e
