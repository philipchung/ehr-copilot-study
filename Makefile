.PHONY: check-analysis check-synthetic check-simulation check-study-app-python check-study-app-frontend

# Unit tests for the analysis package. All fixtures are synthetic.
check-analysis:
	uv run --locked ruff check packages/analysis
	uv run --locked pytest packages/analysis/tests -q

# Generate a synthetic dataset, run the whole analysis and draw every figure.
# Needs Arial, LibreOffice (soffice) and Poppler (pdftoppm).
check-synthetic:
	uv run --locked --package analysis python packages/analysis/scripts/check_flat_mock.py

check-simulation:
	uv run --locked ruff check packages/simulation/src packages/utils/src
	uv run --locked pytest packages/simulation/tests packages/utils/tests -q

# Needs the local PostgreSQL container from packages/study_app/docker-compose.yml.
check-study-app-python:
	uv run --locked ruff check packages/study_app/src packages/study_app/tests
	uv run --locked pytest packages/study_app/tests -q

check-study-app-frontend:
	npm --prefix packages/study_app/frontend run check
