"""Optional genuine AWS integrations. Each activates only when its env vars
are set; otherwise the app says so plainly instead of pretending.

- SNS: publish check-in overdue / hazard alerts to a topic.
- Bedrock: copilot answers via the Converse API, grounded in live context.
- S3: archive analytics snapshot JSON.
Credentials come from the Lambda execution role / environment — never code.
"""
from __future__ import annotations
import json
import os


def sns_publish(subject: str, message: str) -> dict:
    topic = os.getenv("SNS_TOPIC_ARN")
    if not topic:
        return {"sent": False, "reason": "SNS_TOPIC_ARN not configured"}
    import boto3
    resp = boto3.client("sns").publish(TopicArn=topic, Subject=subject[:100], Message=message)
    return {"sent": True, "message_id": resp["MessageId"]}


def bedrock_answer(system_prompt: str, user_prompt: str):
    model_id = os.getenv("BEDROCK_MODEL_ID")
    if not model_id:
        return None
    import boto3
    client = boto3.client("bedrock-runtime",
                          region_name=os.getenv("AWS_REGION", "us-east-1"))
    resp = client.converse(
        modelId=model_id,
        system=[{"text": system_prompt}],
        messages=[{"role": "user", "content": [{"text": user_prompt}]}],
        inferenceConfig={"maxTokens": 600, "temperature": 0.2},
    )
    return resp["output"]["message"]["content"][0]["text"]


def s3_archive(key: str, payload: dict) -> dict:
    bucket = os.getenv("S3_BUCKET")
    if not bucket:
        return {"stored": False, "reason": "S3_BUCKET not configured"}
    import boto3
    boto3.client("s3").put_object(Bucket=bucket, Key=key,
                                  Body=json.dumps(payload).encode(),
                                  ContentType="application/json")
    return {"stored": True, "bucket": bucket, "key": key}


def status() -> dict:
    return {
        "dynamodb": os.getenv("USE_DYNAMODB", "").lower() == "true",
        "sns": bool(os.getenv("SNS_TOPIC_ARN")),
        "bedrock": bool(os.getenv("BEDROCK_MODEL_ID")),
        "s3": bool(os.getenv("S3_BUCKET")),
    }
