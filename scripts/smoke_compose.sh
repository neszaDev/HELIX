#!/usr/bin/env bash
# Asserts the local Compose stack works end to end. Run after `docker compose up -d --wait`.
set -euo pipefail

fail() { echo "FAIL: $*" >&2; exit 1; }
check() { echo "ok: $*"; }

# Published ports must stay on loopback: the db has a fixed local password and ollama no auth.
exposed=$(docker compose --profile local-llm config --format json | python3 -c '
import json, sys
cfg = json.load(sys.stdin)
for name, svc in cfg["services"].items():
    for port in svc.get("ports", []):
        if port.get("host_ip") != "127.0.0.1":
            print(f"{name}:{port.get("published")}")
')
[[ -z "$exposed" ]] || fail "ports not bound to 127.0.0.1: $exposed"
check "published ports bound to 127.0.0.1"

# Root .env* files must never enter the web build context.
probe=.env.smoke-probe
trap 'rm -f "$probe"' EXIT
echo "PROBE=1" > "$probe"
docker build -q -f - . >/dev/null <<'DOCKERFILE' || fail "root .env* file reaches the docker build context"
FROM busybox
COPY . /ctx
RUN test ! -e /ctx/.env.smoke-probe
DOCKERFILE
check "root .env* excluded from build context"

ready=$(curl -fsS http://localhost:8000/api/v1/health/ready) || fail "api readiness unreachable"
[[ "$ready" == *'"db":"ok"'* && "$ready" == *'"migrations":"head"'* ]] || fail "api readiness: $ready"
check "api ready with db: $ready"

proxied=$(curl -fsS http://localhost:3000/api/v1/health) || fail "web rewrite unreachable"
[[ "$proxied" == '{"status":"ok"}' ]] || fail "rewrite returned: $proxied"
check "web /api rewrite reaches api"

root=$(curl -sS -o /dev/null -w '%{http_code} %{redirect_url}' http://localhost:3000/)
[[ "$root" == "307 http://localhost:3000/login" ]] || fail "signed-out / should go to /login: $root"
page=$(curl -fsS http://localhost:3000/login) || fail "login page unreachable"
[[ "$page" == *"HELIX AI"* ]] || fail "page missing product name"
[[ "$page" == *"Ready"* ]] || fail "page does not show ready status"
check "/ redirects to /login, which renders live status"

ext=$(docker compose exec -T db psql -U helix -d helix -Atc \
  "select string_agg(extname, ',' order by extname) from pg_extension") || fail "psql failed"
[[ "$ext" == *citext* && "$ext" == *vector* ]] || fail "extensions: $ext"
check "db extensions: $ext"

# Demo sign-in, me and logout through the web origin, as a browser would.
jar=$(mktemp)
trap 'rm -f "$probe" "$jar"' EXIT
code=$(curl -sS -o /dev/null -w '%{http_code}' -c "$jar" -H 'Content-Type: application/json' \
  -d '{"role":"EMPLOYEE"}' http://localhost:3000/api/v1/auth/demo)
[[ "$code" == 200 ]] || fail "demo login returned $code"
me=$(curl -fsS -b "$jar" http://localhost:3000/api/v1/auth/me) || fail "me failed"
[[ "$me" == *'Bricklore Supply Co. (demo)'* ]] || fail "me returned: $me"
docs=$(curl -fsS -b "$jar" 'http://localhost:3000/api/v1/documents?limit=100') || fail "documents failed"
ready=$(python3 -c 'import json,sys; d=json.load(sys.stdin)["items"]; print(sum(x["status"]=="READY" for x in d), len(d))' <<<"$docs")
[[ "$ready" == "8 8" ]] || fail "demo documents READY/total: $ready"
check "8 seeded demo documents READY"
knowledge=$(curl -fsS -b "$jar" http://localhost:3000/knowledge) || fail "/knowledge page failed"
[[ "$knowledge" == *"DOC-01"* && "$knowledge" == *"Ready"* ]] || fail "/knowledge does not list DOC-01 as Ready"
check "/knowledge renders the demo documents"
admin_ui=$(mktemp)
curl -sS -o /dev/null -c "$admin_ui" -H 'Content-Type: application/json' -d '{"role":"ADMIN"}' http://localhost:3000/api/v1/auth/demo
knowledge=$(curl -fsS -b "$admin_ui" http://localhost:3000/knowledge) || fail "/knowledge as demo admin failed"
rm -f "$admin_ui"
[[ "$knowledge" == *"DOC-01"* && "$knowledge" != *"Choose files"* && "$knowledge" != *'aria-label="Delete '* ]] \
  || fail "demo admin must not see upload or delete"
check "demo admin sees documents without upload or delete"
csrf=$(awk '$6 == "helix_csrf" {print $7}' "$jar")
code=$(curl -sS -o /dev/null -w '%{http_code}' -b "$jar" -X POST -H "X-CSRF-Token: $csrf" \
  http://localhost:3000/api/v1/auth/logout)
[[ "$code" == 204 ]] || fail "logout returned $code"
check "demo login, me and logout through :3000"

# Demo employee asks a policy question; the agent streams SSE through :3000 (LLM_PROVIDER=fake
# unless configured otherwise) and the answer carries a validated citation.
chat_jar=$(mktemp)
trap 'rm -f "$probe" "$jar" "$chat_jar" "${admin_jar:-}"' EXIT
code=$(curl -sS -o /dev/null -w '%{http_code}' -c "$chat_jar" -H 'Content-Type: application/json' \
  -d '{"role":"EMPLOYEE"}' http://localhost:3000/api/v1/auth/demo)
[[ "$code" == 200 ]] || fail "demo employee login returned $code"
csrf=$(awk '$6 == "helix_csrf" {print $7}' "$chat_jar")
conv=$(curl -fsS -b "$chat_jar" -H "X-CSRF-Token: $csrf" -H 'Content-Type: application/json' \
  -d '{"title":"smoke"}' http://localhost:3000/api/v1/conversations) || fail "create conversation failed"
conv_id=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' <<<"$conv")
hdrs=$(mktemp)
stream=$(curl -fsS -N --compressed -D "$hdrs" -b "$chat_jar" -H "X-CSRF-Token: $csrf" -H 'Content-Type: application/json' \
  -d '{"content":"Can a customer return opened boxes of tiles?"}' \
  "http://localhost:3000/api/v1/conversations/$conv_id/messages") || fail "chat stream failed"
verdict=$(python3 -c '
import json, sys
events = [b for b in sys.stdin.read().strip().split("\n\n") if b and not b.startswith(":")]
parsed = [dict(l.split(": ", 1) for l in b.splitlines()) for b in events]
names = [p["event"] for p in parsed]
done = json.loads(parsed[-1]["data"])
print(names[0], names[-1], done.get("status"), names.count("citation") > 0)
' <<<"$stream")
[[ "$verdict" == "run done COMPLETED True" ]] || fail "chat stream verdict: $verdict"
if grep -qi '^content-encoding' "$hdrs"; then fail "SSE was compressed by the proxy (buffers tokens)"; fi
rm -f "$hdrs"
check "agent chat streams run..done COMPLETED with a citation through :3000, uncompressed"

# Approval gate: a ticket request pauses; approval creates the ticket once; a repeat gets 409.
gate=$(curl -fsS -N -b "$chat_jar" -H "X-CSRF-Token: $csrf" -H 'Content-Type: application/json' \
  -d '{"content":"Raise a ticket: ORD-1042 arrived with damaged tiles"}' \
  "http://localhost:3000/api/v1/conversations/$conv_id/messages") || fail "ticket request failed"
read -r run_id call_id paused < <(python3 -c '
import json, sys
events = [b for b in sys.stdin.read().strip().split("\n\n") if b and not b.startswith(":")]
parsed = [dict(l.split(": ", 1) for l in b.splitlines()) for b in events]
data = {p["event"]: json.loads(p["data"]) for p in parsed}
print(data["run"]["run_id"], data["approval_required"]["tool_call_id"], data["done"]["status"])
' <<<"$gate")
[[ "$paused" == "AWAITING_APPROVAL" ]] || fail "ticket request did not pause: $paused"
decision=$(printf '{"tool_call_id":"%s"}' "$call_id")
approved=$(curl -fsS -N -b "$chat_jar" -H "X-CSRF-Token: $csrf" -H 'Content-Type: application/json' \
  -d "$decision" "http://localhost:3000/api/v1/agent/runs/$run_id/approve") || fail "approve failed"
grep -q '"status": "COMPLETED"' <<<"$approved" || fail "approved run did not complete: $approved"
tickets=$(curl -fsS -b "$chat_jar" http://localhost:3000/api/v1/tickets \
  | python3 -c 'import json,sys; print(len(json.load(sys.stdin)["items"]))')
[[ "$tickets" == 1 ]] || fail "expected 1 ticket, got $tickets"
code=$(curl -sS -o /dev/null -w '%{http_code}' -b "$chat_jar" -H "X-CSRF-Token: $csrf" \
  -H 'Content-Type: application/json' -d "$decision" \
  "http://localhost:3000/api/v1/agent/runs/$run_id/approve")
[[ "$code" == 409 ]] || fail "repeat approve returned $code"
check "approval gate: ask → AWAITING_APPROVAL → approve → TCK created once, repeat 409"

# M7 pages: the chat workspace, the conversation with its permit, the run list and the run permit.
page=$(curl -fsS -b "$chat_jar" http://localhost:3000/chat) || fail "/chat page failed"
[[ "$page" == *"Ask about a policy"* ]] || fail "/chat lacks the empty state"
page=$(curl -fsS -b "$chat_jar" "http://localhost:3000/chat/$conv_id") || fail "/chat/{id} failed"
[[ "$page" == *"Permit"* && "$page" == *"RUN-"* && "$page" == *"TCK-"* ]] || fail "/chat/{id} lacks the permit"
page=$(curl -fsS -b "$chat_jar" http://localhost:3000/agent-runs) || fail "/agent-runs failed"
[[ "$page" == *"RUN-"* ]] || fail "/agent-runs lists no run"
page=$(curl -fsS -b "$chat_jar" "http://localhost:3000/agent-runs/$run_id") || fail "run page failed"
[[ "$page" == *"Approved"* && "$page" == *"TCK-"* ]] || fail "run page lacks the approved sign-off"
check "/chat, /chat/{id}, /agent-runs and the approved run permit render"

# Demo admin runs the retrieval eval (proves evals/ and the model ship in the image).
admin_jar=$(mktemp)
trap 'rm -f "$probe" "$jar" "$admin_jar"' EXIT
code=$(curl -sS -o /dev/null -w '%{http_code}' -c "$admin_jar" -H 'Content-Type: application/json' \
  -d '{"role":"ADMIN"}' http://localhost:3000/api/v1/auth/demo)
[[ "$code" == 200 ]] || fail "demo admin login returned $code"
csrf=$(awk '$6 == "helix_csrf" {print $7}' "$admin_jar")
run=$(curl -fsS -b "$admin_jar" -H "X-CSRF-Token: $csrf" -H 'Content-Type: application/json' \
  -d '{"dataset":"helix-core"}' http://localhost:3000/api/v1/evaluations) || fail "evaluation failed"
summary=$(python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["status"], d["summary"]["cases"])' <<<"$run")
[[ "$summary" == "COMPLETED 60" ]] || fail "evaluation status/cases: $summary"
run_id=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' <<<"$run")
detail=$(curl -fsS -b "$admin_jar" "http://localhost:3000/api/v1/evaluations/$run_id") || fail "eval detail failed"
python3 -c 'import json,sys; assert json.load(sys.stdin)["baseline_delta"]["recall_at_k"] == 0' <<<"$detail" \
  || fail "no seeded baseline delta: $detail"
check "retrieval eval COMPLETED over 60 cases, delta vs seeded baseline is 0"

# M8 pages for the demo admin; /settings/ai names models but never a key.
for path in /dashboard /evaluations /settings; do
  page=$(curl -fsS -b "$admin_jar" "http://localhost:3000$path") || fail "$path failed for the demo admin"
  case $path in
    /dashboard) [[ "$page" == *"Success rate"* && "$page" == *"p95 latency"* ]] || fail "/dashboard lacks its figures" ;;
    /evaluations) [[ "$page" == *"helix-core"* && "$page" == *"Run retrieval suite"* ]] || fail "/evaluations lacks the runs" ;;
    /settings) [[ "$page" == *"1 Profile"* && "$page" == *"3 AI"* && "$page" == *"demo account can"* ]] || fail "/settings lacks its sections" ;;
  esac
done
ai=$(curl -fsS -b "$admin_jar" http://localhost:3000/api/v1/settings/ai) || fail "/settings/ai failed"
if grep -qiE 'GROQ_API|gsk_' <<<"$ai"; then fail "/settings/ai leaks a key: $ai"; fi
quota=$(curl -fsS -b "$admin_jar" http://localhost:3000/api/v1/quota) || fail "/quota failed"
[[ "$quota" == *'"live":'* ]] || fail "/quota returned: $quota"
page=$(curl -fsS -b "$chat_jar" http://localhost:3000/evaluations) || fail "/evaluations failed for the employee"
[[ "$page" == *"Admins only"* && "$page" != *"helix-core"* ]] || fail "employee /evaluations is not the 403 page"
check "/dashboard, /evaluations, /settings render; /settings/ai keyless; /quota live; employee gets Admins only"

# Showcase replay: record with the configured model (fake here), then replay without a model call.
docker compose exec -T api python -m app.cli.record_showcase >/dev/null || fail "record_showcase failed"
showcase=$(curl -fsS http://localhost:3000/api/v1/showcase/runs) || fail "/showcase/runs failed"
sc_id=$(python3 -c 'import json,sys; i=json.load(sys.stdin)["items"]; assert len(i) == 3, i; print(i[0]["id"])' <<<"$showcase") \
  || fail "expected 3 showcase runs: $showcase"
replayed=$(curl -fsS -N "http://localhost:3000/api/v1/showcase/runs/$sc_id/stream") || fail "replay stream failed"
first=$(grep -m1 '^event:' <<<"$replayed")
[[ "$replayed" != *"approval_required"* ]] || fail "a replay asked for approval"
[[ "$first" == "event: replay" ]] || fail "replay starts with: $first"
check "record_showcase records 3 runs; the public replay starts with event: replay"

echo "SMOKE PASSED"
