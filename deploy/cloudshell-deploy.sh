#!/bin/bash
set -e
cd ~
rm -rf wintershield-ai
unzip -o wintershield-deploy.zip >/dev/null
cd wintershield-ai/infra
sam build
sam deploy --stack-name wintershield-ai --resolve-s3 --capabilities CAPABILITY_IAM \
  --parameter-overrides BedrockModelId= ApiKey= --no-confirm-changeset --no-fail-on-empty-changeset
echo "=== OUTPUTS ==="
aws cloudformation describe-stacks --stack-name wintershield-ai \
  --query "Stacks[0].Outputs" --output table
