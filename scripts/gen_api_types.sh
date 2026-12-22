#!/usr/bin/env bash
# Regenerates src/lib/api/schema.d.ts from the FastAPI app's OpenAPI schema (no server needed).
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
(cd "$root/api" && uv run python -c '
import json
from app.core.config import Settings
from app.main import create_app
print(json.dumps(create_app(Settings(_env_file=None)).openapi()))
') > "$tmp"
"$root/node_modules/.bin/openapi-typescript" "$tmp" -o "$root/src/lib/api/schema.d.ts"
