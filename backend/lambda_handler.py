"""AWS Lambda entry point (API Gateway -> Flask via serverless-wsgi)."""
from app import app
from serverless_wsgi import handle_request


def handler(event, context):
    return handle_request(app, event, context)
