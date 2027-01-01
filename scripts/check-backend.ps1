# Windows mirror of scripts/check-backend. Exits nonzero on failure.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\services\api")

uv sync --frozen --extra dev
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
uv run ruff check app tests
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
uv run ruff format --check app tests
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
uv run mypy app
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
uv run pytest -q -p no:cacheprovider
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Remove-Item -Force .migration-smoke.db -ErrorAction SilentlyContinue
$env:MIGRATION_DATABASE_URL = "sqlite:///./.migration-smoke.db"
$env:DATABASE_URL = "sqlite:///./.migration-smoke.db"
uv run alembic upgrade head
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
uv run alembic downgrade base
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Remove-Item -Force .migration-smoke.db -ErrorAction SilentlyContinue

Write-Host "check-backend: ok"
