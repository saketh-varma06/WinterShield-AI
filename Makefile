.PHONY: run test deploy
run:
	.venv/bin/python backend/app.py
test:
	.venv/bin/python -m pytest tests/ -v
# Package frontend into the Lambda bundle, then build+deploy with SAM.
deploy:
	rm -rf backend/frontend && cp -r frontend backend/frontend
	cd infra && sam build && sam deploy --guided
