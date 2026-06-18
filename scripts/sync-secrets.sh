#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
CDK_DIR="$PROJECT_ROOT/infra/platform"

set -a
# shellcheck disable=SC1090
source "$PROJECT_ROOT/.env"
set +a

PROJECT_NAME="${PROJECT_NAME:-SkyOwlNova}"
AWS_REGION="${AWS_REGION:-us-east-1}"
SECRET_NAME="${PROJECT_NAME}/app-secrets"

for var in TWILIO_AUTH_TOKEN TWILIO_API_KEY TWILIO_API_SECRET; do
  if [ -z "${!var:-}" ]; then
    echo "[ERROR] $var is required in .env"
    exit 1
  fi
done

echo "[INFO] Deploying ${PROJECT_NAME}-Secrets..."
cd "$CDK_DIR"
npm install --silent
npx cdk bootstrap >/dev/null 2>&1 || true
npx cdk deploy "${PROJECT_NAME}-Secrets" --require-approval never

SECRET_JSON=$(
  python3 - <<'PY'
import json, os
print(json.dumps({
    "TWILIO_AUTH_TOKEN": os.environ["TWILIO_AUTH_TOKEN"],
    "TWILIO_API_KEY": os.environ["TWILIO_API_KEY"],
    "TWILIO_API_SECRET": os.environ["TWILIO_API_SECRET"],
}))
PY
)

aws secretsmanager put-secret-value \
  --region "$AWS_REGION" \
  --secret-id "$SECRET_NAME" \
  --secret-string "$SECRET_JSON" >/dev/null

echo "[INFO] Secrets synced to ${SECRET_NAME}"