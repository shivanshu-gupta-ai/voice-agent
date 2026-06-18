#!/usr/bin/env bash
# Build Nova Sonic container in AWS CodeBuild and push to ECR (no local Docker).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

RED='\033[0;31m'
GREEN='\033[0;32m'
NC='\033[0m'

info()  { echo -e "${GREEN}[INFO]${NC} $1"; }
error() { echo -e "${RED}[ERROR]${NC} $1"; }

if [ -f "$PROJECT_ROOT/.env" ]; then
  set -a
  # shellcheck disable=SC1090
  source "$PROJECT_ROOT/.env"
  set +a
fi

PROJECT_NAME="${PROJECT_NAME:-SkyOwlNova}"
AWS_REGION="${AWS_REGION:-us-east-1}"
PROJECT_NAME_LOWER=$(echo "$PROJECT_NAME" | tr '[:upper:]' '[:lower:]')
ECR_REPO_NAME="${PROJECT_NAME_LOWER}-repo"
CODEBUILD_PROJECT="${PROJECT_NAME}-ecr-build"
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
SOURCE_BUCKET="${PROJECT_NAME_LOWER}-codebuild-source-${ACCOUNT_ID}"
BUILD_ROLE_NAME="${PROJECT_NAME}-codebuild-ecr-role"
ECR_URI="${ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com/${ECR_REPO_NAME}"
IMAGE_TAG="nova-voice"

ensure_ecr_repo() {
  if aws ecr describe-repositories --repository-names "$ECR_REPO_NAME" --region "$AWS_REGION" >/dev/null 2>&1; then
    info "ECR repo exists: $ECR_REPO_NAME"
  else
    info "Creating ECR repo: $ECR_REPO_NAME"
    aws ecr create-repository \
      --repository-name "$ECR_REPO_NAME" \
      --region "$AWS_REGION" \
      --image-scanning-configuration scanOnPush=true >/dev/null
  fi
}

ensure_source_bucket() {
  if aws s3api head-bucket --bucket "$SOURCE_BUCKET" 2>/dev/null; then
    return
  fi
  info "Creating source bucket: $SOURCE_BUCKET"
  if [ "$AWS_REGION" = "us-east-1" ]; then
    aws s3api create-bucket --bucket "$SOURCE_BUCKET" --region "$AWS_REGION" >/dev/null
  else
    aws s3api create-bucket --bucket "$SOURCE_BUCKET" --region "$AWS_REGION" \
      --create-bucket-configuration "LocationConstraint=${AWS_REGION}" >/dev/null
  fi
}

ensure_codebuild_role() {
  if aws iam get-role --role-name "$BUILD_ROLE_NAME" >/dev/null 2>&1; then
    return
  fi
  info "Creating CodeBuild role: $BUILD_ROLE_NAME"
  aws iam create-role --role-name "$BUILD_ROLE_NAME" \
    --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"codebuild.amazonaws.com"},"Action":"sts:AssumeRole"}]}' >/dev/null
  aws iam put-role-policy --role-name "$BUILD_ROLE_NAME" \
    --policy-name "${BUILD_ROLE_NAME}-policy" \
    --policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["ecr:*","s3:GetObject","s3:ListBucket","logs:*"],"Resource":"*"}]}' >/dev/null
  sleep 10
}

ensure_codebuild_project() {
  ROLE_ARN=$(aws iam get-role --role-name "$BUILD_ROLE_NAME" --query Role.Arn --output text)
  if aws codebuild batch-get-projects --names "$CODEBUILD_PROJECT" --region "$AWS_REGION" \
    --query 'projects[0].name' --output text 2>/dev/null | grep -q "$CODEBUILD_PROJECT"; then
    return
  fi
  info "Creating CodeBuild project: $CODEBUILD_PROJECT"
  aws codebuild create-project \
    --name "$CODEBUILD_PROJECT" \
    --region "$AWS_REGION" \
    --source "{\"type\":\"S3\",\"location\":\"${SOURCE_BUCKET}/source.zip\"}" \
    --artifacts '{"type":"NO_ARTIFACTS"}' \
    --environment "{\"type\":\"LINUX_CONTAINER\",\"image\":\"aws/codebuild/amazonlinux-x86_64-standard:5.0\",\"computeType\":\"BUILD_GENERAL1_MEDIUM\",\"privilegedMode\":true}" \
    --service-role "$ROLE_ARN" \
    --timeout-in-minutes 30 >/dev/null
}

package_and_upload() {
  local zip_path="/tmp/${PROJECT_NAME}-codebuild-source.zip"
  rm -f "$zip_path"
  cd "$PROJECT_ROOT"
  zip -qr "$zip_path" . \
    -x ".git/*" -x "node_modules/*" -x ".venv/*" -x "legacy-typescript/*" -x "*.pyc" -x ".DS_Store"
  local s3_key="builds/$(date +%Y%m%d-%H%M%S)-source.zip"
  aws s3 cp "$zip_path" "s3://${SOURCE_BUCKET}/${s3_key}" --region "$AWS_REGION" >/dev/null
  SOURCE_S3_LOCATION="${SOURCE_BUCKET}/${s3_key}"
}

run_codebuild() {
  local buildspec
  buildspec=$(cat <<BUILDSPEC
version: 0.2
phases:
  pre_build:
    commands:
      - aws ecr get-login-password --region \$AWS_REGION | docker login --username AWS --password-stdin \${ECR_URI%/*}
  build:
    commands:
      - docker build --platform linux/amd64 -t \$ECR_URI:${IMAGE_TAG} .
      - docker push \$ECR_URI:${IMAGE_TAG}
BUILDSPEC
)
  BUILD_ID=$(aws codebuild start-build \
    --region "$AWS_REGION" \
    --project-name "$CODEBUILD_PROJECT" \
    --source-type-override S3 \
    --source-location-override "${SOURCE_S3_LOCATION}" \
    --buildspec-override "$buildspec" \
    --environment-variables-override \
      "name=AWS_REGION,value=${AWS_REGION},type=PLAINTEXT" \
      "name=ECR_URI,value=${ECR_URI},type=PLAINTEXT" \
    --query 'build.id' --output text)

  info "CodeBuild started: $BUILD_ID"
  while true; do
    STATUS=$(aws codebuild batch-get-builds --ids "$BUILD_ID" --region "$AWS_REGION" \
      --query 'builds[0].buildStatus' --output text)
    case "$STATUS" in
      SUCCEEDED)
        info "Image pushed: ${ECR_URI}:${IMAGE_TAG}"
        return 0 ;;
      FAILED|FAULT|STOPPED|TIMED_OUT)
        error "CodeBuild failed: $STATUS"
        exit 1 ;;
      *) sleep 15 ;;
    esac
  done
}

info "Building ${ECR_URI}:${IMAGE_TAG} via CodeBuild"
ensure_ecr_repo
ensure_source_bucket
ensure_codebuild_role
ensure_codebuild_project
package_and_upload
run_codebuild