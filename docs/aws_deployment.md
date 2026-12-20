# AWS deployment (SAM)

Prerequisites: AWS account, AWS CLI configured (`aws configure`), SAM CLI installed.
The same Flask app runs in Lambda via `serverless-wsgi` (proper WSGI adapter —
not Flask's dev server).

```bash
make deploy
# = cp -r frontend backend/frontend && cd infra && sam build && sam deploy --guided
```
Guided deploy asks for stack name/region and two parameters:
- `BedrockModelId` — e.g. `anthropic.claude-3-haiku-20240307-v1:0`.
  First grant model access in the Amazon Bedrock console (Model access page)
  for your account/region, otherwise leave empty (rule-engine copilot).
- `ApiKey` — optional; if set, write endpoints require `X-API-Key`.

## What gets created
- **API Gateway** (REST) → **Lambda** (Python 3.12, 512 MB, 30 s)
- **DynamoDB** single table (on-demand, PITR) — reports, check-ins, journeys, assessments
- **SNS topic** "WinterShield Alerts" — subscribe trusted contacts:
  `aws sns subscribe --topic-arn <AlertTopicArn output> --protocol email --notification-endpoint you@example.com`
- **S3 bucket** (encrypted, public access blocked) — analytics archives
- IAM policies scoped to those resources + `bedrock:InvokeModel`

Outputs include the public `ApiUrl`. Verify: `curl <ApiUrl>api/health` should show
`storage: dynamodb` and the configured AWS services true.

## Honest status
This infrastructure is code-complete but only becomes "live AWS" after you deploy
with your credentials. Until then the app runs locally on SQLite and the UI badge
says so. Do not claim Bedrock/DynamoDB/SNS in the demo unless `/api/health` on the
deployed URL confirms them.
