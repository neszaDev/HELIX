#!/usr/bin/env bash
# Fail if a production build ships a secret-looking string to the browser.
# Usage: scripts/check_bundle_secrets.sh [build dir, default .next]. Run after `pnpm build`.
set -euo pipefail
dir="${1:-.next}"
[ -d "$dir/static" ] || { echo "no $dir/static: run pnpm build first" >&2; exit 2; }
pattern='gsk_[A-Za-z0-9]|GROQ_API_KEY|SESSION_SECRET|DATABASE_URL|postgresql\+psycopg://|BACKUP_PASSPHRASE|-----BEGIN [A-Z ]*PRIVATE KEY'
# Client chunks, plus the server-rendered HTML and RSC payloads that are sent to the browser.
hits=$(grep -rlE "$pattern" "$dir/static" $(find "$dir/server/app" -name '*.html' -o -name '*.rsc' 2>/dev/null) 2>/dev/null || true)
if [ -n "$hits" ]; then
  echo "secret-looking strings in the client bundle:"; echo "$hits"; exit 1
fi
echo "bundle clean: no secret patterns in $dir/static or prerendered pages"
