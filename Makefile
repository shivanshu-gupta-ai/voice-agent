.PHONY: help install dev client seed run-local call outbound setup-aws sync-secrets build-push-ecr run-cloudfront deploy-production setup-twilio destroy-aws

VENV ?= ../.venv
PY ?= $(VENV)/bin/python
UVICORN ?= $(VENV)/bin/uvicorn
PORT ?= 8080
CDK_DIR := infra/platform

# Load .env for Make targets
ifneq (,$(wildcard ./.env))
  include .env
  export
endif

PROJECT_NAME ?= SkyOwlNova
AWS_REGION ?= us-east-1
ECR_REPO_NAME := $(shell echo $(PROJECT_NAME) | tr '[:upper:]' '[:lower:]')-repo

help:
	@echo "SkyOwl Nova Sonic Voice"
	@echo ""
	@echo "Local browser test:"
	@echo "  make dev / make client"
	@echo ""
	@echo "Phone test (no browser):"
	@echo "  make call              call OUTBOUND_TO_NUMBER from .env"
	@echo "  make call TO=+91...    call a specific number"
	@echo ""
	@echo "AWS production (phone via CloudFront):"
	@echo "  make deploy-production"
	@echo "  — or step by step:"
	@echo "  make sync-secrets"
	@echo "  make setup-aws"
	@echo "  make build-push-ecr"
	@echo "  make run-cloudfront"

install:
	$(PY) -m pip install -e .

dev:
	set -a && [ -f .env ] && . ./.env && set +a; \
	$(UVICORN) app.main:app --host 0.0.0.0 --port $${PORT:-$(PORT)}

client:
	$(PY) client/client.py --ws-url ws://localhost:$${PORT:-$(PORT)}/ws

seed:
	$(PY) scripts/seed_data.py

run-local:
	$(PY) scripts/local_mic.py

call outbound:
	$(PY) scripts/call.py $(if $(TO),--to $(TO),)

sync-secrets:
	@bash scripts/sync-secrets.sh

setup-aws:
	@echo "[INFO] Deploying DynamoDB (CDK Data stack)..."
	@cd $(CDK_DIR) && npm install --silent && (npx cdk bootstrap 2>/dev/null || true); \
	if npx cdk deploy $(PROJECT_NAME)-Data --require-approval never 2>&1; then \
	  echo "[INFO] Data stack deployed."; \
	else \
	  echo "[WARN] Data stack skipped — tables may already exist (from make seed)."; \
	fi
	@echo "[INFO] Seeding DynamoDB..."
	@$(PY) scripts/seed_data.py

build-push-ecr:
	@bash scripts/build-push-ecr-codebuild.sh

run-cloudfront:
	@if [ "$(DEPLOYMENT_MODE)" = "production" ]; then $(MAKE) sync-secrets; fi
	@echo "[1/5] Building image via CodeBuild → ECR..."
	@$(MAKE) build-push-ecr
	@echo "[2/5] Deploying ServerCloudFront stack (5-10 min first time)..."
	@cd $(CDK_DIR) && npm install --silent && npx cdk deploy $(PROJECT_NAME)-ServerCloudFront --require-approval never
	@echo "[3/5] Forcing ECS redeployment..."
	@CF_CLUSTER=$$(aws cloudformation describe-stacks --stack-name $(PROJECT_NAME)-ServerCloudFront --region $(AWS_REGION) --query "Stacks[0].Outputs[?OutputKey=='ClusterName'].OutputValue | [0]" --output text 2>/dev/null); \
	CF_SVC=$$(aws cloudformation describe-stacks --stack-name $(PROJECT_NAME)-ServerCloudFront --region $(AWS_REGION) --query "Stacks[0].Outputs[?OutputKey=='NovaVoiceServiceName'].OutputValue | [0]" --output text 2>/dev/null); \
	if [ -n "$$CF_CLUSTER" ] && [ -n "$$CF_SVC" ] && [ "$$CF_CLUSTER" != "None" ]; then \
	  aws ecs update-service --cluster $$CF_CLUSTER --service $$CF_SVC --force-new-deployment --region $(AWS_REGION) --no-cli-pager >/dev/null 2>&1 || true; \
	  echo "[INFO] ECS service redeployed: $$CF_SVC"; \
	fi
	@echo "[4/5] Updating .env with CloudFront domain..."
	@CF_DOMAIN=$$(aws cloudformation describe-stacks --stack-name $(PROJECT_NAME)-ServerCloudFront --region $(AWS_REGION) --query "Stacks[0].Outputs[?OutputKey=='CloudFrontDomain'].OutputValue | [0]" --output text); \
	if [ -z "$$CF_DOMAIN" ] || [ "$$CF_DOMAIN" = "None" ]; then echo "[ERROR] No CloudFront domain"; exit 1; fi; \
	if grep -q "^PUBLIC_HOST=" .env 2>/dev/null; then sed -i.bak "s|^PUBLIC_HOST=.*|PUBLIC_HOST=$$CF_DOMAIN|" .env && rm -f .env.bak; else echo "PUBLIC_HOST=$$CF_DOMAIN" >> .env; fi; \
	if grep -q "^TWILIO_VOICE_PUBLIC_DOMAIN=" .env 2>/dev/null; then sed -i.bak "s|^TWILIO_VOICE_PUBLIC_DOMAIN=.*|TWILIO_VOICE_PUBLIC_DOMAIN=$$CF_DOMAIN|" .env && rm -f .env.bak; else echo "TWILIO_VOICE_PUBLIC_DOMAIN=$$CF_DOMAIN" >> .env; fi; \
	echo "[INFO] PUBLIC_HOST=$$CF_DOMAIN"
	@echo "[5/5] Updating Twilio voice webhook..."
	@CF_DOMAIN=$$(grep "^PUBLIC_HOST=" .env | cut -d= -f2-); \
	bash scripts/setup-twilio-webhook.sh "$$CF_DOMAIN"; \
	echo ""; \
	echo "##############################################################"; \
	echo "#  Nova Sonic deployed"; \
	echo "#  Voice webhook: https://$$CF_DOMAIN/incoming-call"; \
	echo "#  Call $(TWILIO_PHONE_NUMBER)"; \
	echo "##############################################################"

deploy-production:
	@bash scripts/deploy-production.sh

setup-twilio:
	@test -n "$(HOST)" || (echo "Usage: make setup-twilio HOST=<cloudfront-domain>" && exit 1)
	@bash scripts/setup-twilio-webhook.sh "$(HOST)"

destroy-aws:
	@cd $(CDK_DIR) && npx cdk destroy $(PROJECT_NAME)-ServerCloudFront $(PROJECT_NAME)-Data $(PROJECT_NAME)-Secrets --force