#!/usr/bin/env bash
# Point Twilio voice webhook at Nova Sonic /incoming-call endpoint.
# Usage: ./scripts/setup-twilio-webhook.sh <public-host>
#   e.g. ./scripts/setup-twilio-webhook.sh abc123.ngrok-free.app
#   e.g. ./scripts/setup-twilio-webhook.sh d1234.cloudfront.net

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ENV_FILE="$PROJECT_ROOT/.env"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

info()  { echo -e "${GREEN}[INFO]${NC} $1"; }
warn()  { echo -e "${YELLOW}[WARN]${NC} $1"; }
error() { echo -e "${RED}[ERROR]${NC} $1"; }

DOMAIN="${1:-}"
if [ -z "$DOMAIN" ]; then
  error "Usage: $0 <public-host>"
  error "  ngrok:      $0 abc123.ngrok-free.app"
  error "  CloudFront: $0 d1234abcd.cloudfront.net"
  exit 1
fi

DOMAIN="${DOMAIN#https://}"
DOMAIN="${DOMAIN#http://}"
DOMAIN="${DOMAIN%%/*}"

if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
fi

for var in TWILIO_ACCOUNT_SID TWILIO_PHONE_NUMBER; do
  if [ -z "${!var:-}" ]; then
    error "$var is required in .env"
    exit 1
  fi
done

if [ -z "${TWILIO_AUTH_TOKEN:-}" ]; then
  error "TWILIO_AUTH_TOKEN is required to update the phone webhook via Twilio REST API."
  error "Copy it from sample-bedrock-agentcore-twilio-agent-connect-reference/.env"
  exit 1
fi

PHONE_NUMBER="${TWILIO_PHONE_NUMBER}"
VOICE_URL="https://${DOMAIN}/incoming-call"

info "Updating Twilio voice webhook for ${PHONE_NUMBER}"
info "  VoiceUrl: ${VOICE_URL}"

PHONE_SID=$(curl -s \
  "https://api.twilio.com/2010-04-01/Accounts/${TWILIO_ACCOUNT_SID}/IncomingPhoneNumbers.json?PhoneNumber=${PHONE_NUMBER}" \
  -u "${TWILIO_ACCOUNT_SID}:${TWILIO_AUTH_TOKEN}" \
  | python3 -c "import sys,json; nums=json.load(sys.stdin).get('incoming_phone_numbers',[]); print(nums[0]['sid'] if nums else '')" \
  2>/dev/null)

if [ -z "$PHONE_SID" ]; then
  error "Could not find phone number SID for ${PHONE_NUMBER}"
  exit 1
fi

curl -s -X POST \
  "https://api.twilio.com/2010-04-01/Accounts/${TWILIO_ACCOUNT_SID}/IncomingPhoneNumbers/${PHONE_SID}.json" \
  --data-urlencode "VoiceUrl=${VOICE_URL}" \
  --data-urlencode "VoiceMethod=POST" \
  -u "${TWILIO_ACCOUNT_SID}:${TWILIO_AUTH_TOKEN}" >/dev/null

info "Voice webhook updated successfully."

update_env() {
  local key="$1" val="$2"
  if grep -q "^${key}=" "$ENV_FILE" 2>/dev/null; then
    if [[ "$OSTYPE" == darwin* ]]; then
      sed -i '' "s|^${key}=.*|${key}=${val}|" "$ENV_FILE"
    else
      sed -i "s|^${key}=.*|${key}=${val}|" "$ENV_FILE"
    fi
  else
    echo "${key}=${val}" >>"$ENV_FILE"
  fi
}

update_env "PUBLIC_HOST" "$DOMAIN"
update_env "TWILIO_VOICE_PUBLIC_DOMAIN" "$DOMAIN"
info "Updated .env: PUBLIC_HOST=${DOMAIN}"

warn "This switches ${PHONE_NUMBER} to Nova Sonic Media Streams."
warn "The old Conversation Relay project will stop receiving calls until you switch the webhook back to /twiml."