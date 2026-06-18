#!/usr/bin/env bash
# Local phone testing: expose :8080 via ngrok and update Twilio voice webhook.
# Prerequisites: ngrok installed, TWILIO_AUTH_TOKEN in .env

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

if [ -f "$PROJECT_ROOT/.env" ]; then
  set -a
  # shellcheck disable=SC1090
  source "$PROJECT_ROOT/.env"
  set +a
fi

PORT="${PORT:-8080}"

if ! command -v ngrok >/dev/null 2>&1; then
  echo "ngrok not found. Install: brew install ngrok/ngrok/ngrok"
  exit 1
fi

if [ -n "${NGROK_AUTHTOKEN:-}" ]; then
  ngrok config add-authtoken "$NGROK_AUTHTOKEN" >/dev/null 2>&1 || true
fi

if ! ngrok config check >/dev/null 2>&1; then
  echo "ngrok authtoken required. Run once:"
  echo "  ngrok config add-authtoken <your-token>"
  echo "  Get token: https://dashboard.ngrok.com/get-started/your-authtoken"
  echo "Or set NGROK_AUTHTOKEN in .env"
  exit 1
fi

echo "Starting ngrok tunnel on port ${PORT}..."
echo "Ensure the Nova Sonic server is running: make dev"
echo ""

# Start ngrok in background, capture public URL
ngrok http "$PORT" --log=stdout >/tmp/skyowl-nova-ngrok.log 2>&1 &
NGROK_PID=$!
trap 'kill $NGROK_PID 2>/dev/null || true' EXIT

echo "Waiting for ngrok URL..."
for _ in $(seq 1 30); do
  NGROK_URL=$(curl -s http://127.0.0.1:4040/api/tunnels 2>/dev/null \
    | python3 -c "import sys,json; d=json.load(sys.stdin); ts=[t for t in d.get('tunnels',[]) if t.get('proto')=='https']; print(ts[0]['public_url'].replace('https://','') if ts else '')" 2>/dev/null || true)
  if [ -n "$NGROK_URL" ]; then
    break
  fi
  sleep 1
done

if [ -z "$NGROK_URL" ]; then
  echo "Failed to get ngrok URL. Check /tmp/skyowl-nova-ngrok.log"
  exit 1
fi

echo "ngrok host: ${NGROK_URL}"
"$SCRIPT_DIR/setup-twilio-webhook.sh" "$NGROK_URL"

echo ""
echo "Ready. Call ${TWILIO_PHONE_NUMBER:-your Twilio number} to test Nova Sonic."
echo "TwiML will stream audio to wss://${NGROK_URL}/media-stream"
echo "Press Ctrl+C to stop ngrok."

wait $NGROK_PID