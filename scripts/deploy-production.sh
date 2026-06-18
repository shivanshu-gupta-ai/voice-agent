#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

cd "$PROJECT_ROOT"

for var in PROJECT_NAME AWS_REGION TWILIO_ACCOUNT_SID TWILIO_AUTH_TOKEN TWILIO_PHONE_NUMBER; do
  if [ -z "${!var:-}" ]; then
    echo "[ERROR] $var is required in .env"
    exit 1
  fi
done

if ! aws sts get-caller-identity >/dev/null 2>&1; then
  echo "[ERROR] AWS credentials not configured"
  exit 1
fi

echo "========================================"
echo "SkyOwl Nova Sonic — AWS Production Deploy"
echo "  Project: ${PROJECT_NAME}"
echo "  Region:  ${AWS_REGION}"
echo "========================================"

make sync-secrets
make setup-aws
make run-cloudfront

echo ""
echo "Deployment complete. Call ${TWILIO_PHONE_NUMBER} to test."