#!/bin/bash
# Container entry point: run Showdown and Django together, and exit if either one dies
# so Cloud Run starts a fresh container.
cd "$(dirname "$0")" || exit 1

(cd "$SHOWDOWN_DIR" && exec node pokemon-showdown start --no-security --skip-build 8000) &
showdown=$!
trap 'kill $(jobs -p) 2>/dev/null; wait; exit 0' TERM INT

# Open $PORT only once Showdown answers, so Cloud Run sends no visitors before then.
until (exec 3<>/dev/tcp/127.0.0.1/8000) 2>/dev/null; do
    kill -0 "$showdown" 2>/dev/null || { echo "Showdown failed to start" >&2; exit 1; }
    sleep 0.5
done

# One worker: battles live in this process's memory.
gunicorn --chdir web/api config.wsgi --bind "0.0.0.0:${PORT:-8080}" --workers 1 --threads 16 --timeout 120 &

wait -n
echo "Showdown or Django exited; stopping the container" >&2
kill $(jobs -p) 2>/dev/null
exit 1
