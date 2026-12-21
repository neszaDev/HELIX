#!/bin/sh
# Migrate, seed the demo org (no-op unless DEMO_MODE=true), then hand PID 1 to the server.
set -e
alembic upgrade head
python -m app.cli.seed
exec "$@"
