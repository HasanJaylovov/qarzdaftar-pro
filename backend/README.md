# QarzFy V25 API

Initial backend foundation for the online QarzFy platform. This service is separate from the existing Android V24 application and its legacy Flask admin server.

## Local setup

Python 3.11+ is recommended.

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

Health checks:
- `GET /health`
- `GET /api/v1/health`

## Database

The SQLAlchemy models are in `app/models.py`. The API deliberately does not create or migrate database tables at application startup. Alembic migrations must be reviewed and applied explicitly after a staging database exists.

Set `DATABASE_URL` to a PostgreSQL connection string using the `postgresql+asyncpg://` scheme.

## Security notes

- Set a unique, randomly generated `JWT_SECRET` (32+ characters) in the deployment environment.
- Never commit real secrets or a populated `.env`.
- Tenant context is resolved from a verified access token and an active, unblocked membership. API handlers must use `TenantContext.store_id`; do not accept a tenant ID from request bodies as authority.
- Financial records are append-oriented. Corrections should be represented as reversal/adjustment entries rather than destructive edits.
- Role checks are provided by `require_roles`; granular permission checks are a follow-up implementation.
- No production database, Render service, or deployment is configured by this scaffold.

## Tests

```bash
pip install -r requirements.txt
pip install httpx pytest
pytest -q
```
