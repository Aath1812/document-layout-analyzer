.PHONY: install dev-api dev-ui test check build up down samples

install:
	pip install torch torchvision
	pip install -r backend/requirements-dev.txt
	cd frontend && npm install

dev-api:
	cd backend && uvicorn app.main:app --reload --port 8000

dev-ui:
	cd frontend && npm run dev

samples:
	python scripts/make_samples.py

test:
	cd backend && pytest
	cd frontend && npm run build

# Local quality gates (spec §13). Run before every deploy.
check:
	ruff check backend/app inference scripts
	black --check backend/app inference scripts
	bandit -q -c pyproject.toml -r backend/app inference
	cd backend && pytest -q
	cd frontend && npm run lint && npm run build
	python scripts/verify_weights.py --gate 0.75 --require yolov8_publaynet_seg.pt

up:
	docker compose up -d --build

down:
	docker compose down
