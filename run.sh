#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if [ "${1:-}" != "--local" ]; then
  exec docker compose up --build
fi
shift


for port in 8000 5500; do
  if command -v lsof >/dev/null && lsof -nP -iTCP:"$port" -sTCP:LISTEN -t >/dev/null 2>&1; then
    echo "Port $port is already in use. Stop the existing app with Ctrl+C in its terminal, then run ./run.sh again." >&2
    exit 1
  fi
done

API_PID=""
FE_PID=""
cleanup() {
  trap - EXIT
  if [ -n "$API_PID" ]; then kill "$API_PID" 2>/dev/null || true; fi
  if [ -n "$FE_PID" ]; then kill "$FE_PID" 2>/dev/null || true; fi
  wait 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

echo "Starting API on http://127.0.0.1:8000 ..."
PYTHONPATH=. python3 -m uvicorn argqa.api:app --reload --reload-dir argqa --host 127.0.0.1 --port 8000 &
API_PID=$!

echo "Starting frontend on http://127.0.0.1:5500 ..."
python3 -m http.server 5500 --bind 127.0.0.1 --directory frontend &
FE_PID=$!

python3 - <<'PY'
import time
import urllib.request

pending = {'API': 'http://127.0.0.1:8000/api/debates',
           'frontend': 'http://127.0.0.1:5500/'}
for attempt in range(30):
    for name, url in list(pending.items()):
        try:
            with urllib.request.urlopen(url, timeout=0.5) as response:
                if response.status == 200:
                    del pending[name]
        except (OSError, urllib.error.URLError):
            pass
    if not pending:
        break
    time.sleep(0.25)
else:
    raise SystemExit('Could not start ' + ', '.join(pending) + '. See the error above. Stopping both servers.')
PY

echo "Open http://127.0.0.1:5500 in your browser."
echo "API docs: http://127.0.0.1:8000/docs"

while kill -0 "$API_PID" 2>/dev/null && kill -0 "$FE_PID" 2>/dev/null; do
  sleep 1
done
echo "A server stopped. Shutting down the app." >&2
exit 1
