#!/usr/bin/env bash
set -euo pipefail

AWS_REGION="${AWS_REGION:-ap-southeast-2}"
AWS_ACCOUNT_ID="${AWS_ACCOUNT_ID:?Set AWS_ACCOUNT_ID}"
S3_BUCKET_NAME="${S3_BUCKET_NAME:?Set S3_BUCKET_NAME}"
IMAGE_TAG="${IMAGE_TAG:?Set IMAGE_TAG}"
SECRET_PARAMETER="/marketflow/pilot/secrets"
APP_DIR="/opt/marketflow"

mkdir -p "$APP_DIR"
aws s3 cp "s3://${S3_BUCKET_NAME}/deployment/compose.yml" "$APP_DIR/compose.yml" --region "$AWS_REGION"

secret_json="$(aws ssm get-parameter \
  --name "$SECRET_PARAMETER" \
  --with-decryption \
  --query 'Parameter.Value' \
  --output text \
  --region "$AWS_REGION")"
export MARKETFLOW_SECRET_JSON="$secret_json"
export AWS_REGION AWS_ACCOUNT_ID S3_BUCKET_NAME IMAGE_TAG
python3 - <<'PY'
import json
import os
from pathlib import Path

secret = json.loads(os.environ.pop("MARKETFLOW_SECRET_JSON"))
required = ("db_password", "jwt_secret", "pii_key")
if any(not isinstance(secret.get(key), str) or len(secret[key]) < 32 for key in required):
    raise SystemExit("Runtime secret parameter must contain 32+ character db_password, jwt_secret, and pii_key values.")
values = {
    "AWS_ACCOUNT_ID": os.environ["AWS_ACCOUNT_ID"],
    "AWS_REGION": os.environ["AWS_REGION"],
    "S3_BUCKET_NAME": os.environ["S3_BUCKET_NAME"],
    "IMAGE_TAG": os.environ["IMAGE_TAG"],
    "RETENTION_DAYS": "7",
    "PILOT_DB_PASSWORD": secret["db_password"],
    "PILOT_JWT_SECRET": secret["jwt_secret"],
    "PILOT_PII_KEY": secret["pii_key"],
}
target = Path("/opt/marketflow/.env")
target.write_text("".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8")
target.chmod(0o600)
PY
unset secret_json MARKETFLOW_SECRET_JSON

registry="${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"
aws ecr get-login-password --region "$AWS_REGION" | docker login --username AWS --password-stdin "$registry" >/dev/null
docker compose --project-directory "$APP_DIR" --env-file "$APP_DIR/.env" -f "$APP_DIR/compose.yml" pull
docker compose --project-directory "$APP_DIR" --env-file "$APP_DIR/.env" -f "$APP_DIR/compose.yml" up -d --wait
curl --fail --silent --show-error http://127.0.0.1:5180/health
printf '\nMarketFlow pilot containers are healthy.\n'
