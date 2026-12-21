#!/usr/bin/env bash
set -euo pipefail

workspace_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
api_dir="$workspace_root/backend/chirps"
log_file="/tmp/rootpulse-api.log"
pid_file="/tmp/rootpulse-api.pid"

if [[ ! -f "$api_dir/api.py" ]]; then
  echo "RootPulse API entrypoint not found: $api_dir/api.py" >&2
  exit 1
fi

if [[ -f "$pid_file" ]] && kill -0 "$(cat "$pid_file")" 2>/dev/null; then
  echo "RootPulse API process is already running (PID $(cat "$pid_file"))."
  exit 0
fi

cd "$api_dir"
nohup python -m uvicorn api:app --host 0.0.0.0 --port 8000 --workers 1 >"$log_file" 2>&1 &
echo "$!" >"$pid_file"

for attempt in $(seq 1 30); do
  if python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).read()" >/dev/null 2>&1; then
    echo "RootPulse API is healthy at http://127.0.0.1:8000/healthz"
    echo "Codespaces forwards port 8000 privately. Protected API routes still require configured authentication."
    exit 0
  fi
  sleep 1
done

echo "RootPulse API did not become healthy. Recent server log:" >&2
tail -n 80 "$log_file" >&2 || true
exit 1
