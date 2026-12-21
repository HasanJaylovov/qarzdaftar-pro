# QarzFy V25 API

Initial backend foundation for the online QarzFy platform. This service is separate from the existing Android V24 application and its legacy Flask admin server.

## Local setup

Python 3.11+ is recommended.

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
uvicorn app.main:app --reload
```

## Database migrations

Set `DATABASE_URL` to a PostgreSQL connection string using `postgresql+asyncpg://`. Application requests use asyncpg; Alembic's online migration runner uses psycopg.

```bash
alembic upgrade head
```

The application does not create tables at startup. Migrations are versioned and explicitly define the schema; back up any database before applying them.

## Implemented API routes

- `POST /api/v1/auth/register`, `POST /api/v1/auth/login`.
- `GET /api/v1/members`, `POST /api/v1/members`, `PATCH /api/v1/members/{id}/block`.
- `GET /api/v1/clients`, `GET /api/v1/clients/{id}`, `POST /api/v1/clients`.
- `POST /api/v1/transactions/debt`, `POST /api/v1/transactions/payment`, `GET /api/v1/transactions`.
- `GET /api/v1/products`, `POST /api/v1/products`, `POST /api/v1/products/{id}/adjust`.
- `GET /api/v1/cash/summary`, `GET /api/v1/cash/entries`, `POST /api/v1/cash/entries`.
- `GET /api/v1/reports/summary`.

Debt/payment requests require an `Idempotency-Key` header. Cash and stock changes are audit logged. The report summary calculates totals from the transaction ledger, not client-supplied balances.

## Security notes

- Set a unique, randomly generated `JWT_SECRET` (32+ characters) in deployment environment variables.
- Never commit real secrets or a populated `.env`.
- Tenant context comes from the verified token and active membership; handlers scope data by `TenantContext.store_id`.
- Only the owner can create or block employee memberships. Managers can view memberships but cannot grant elevated roles.
- Fine-grained permission JSON is stored but not yet enforced by endpoint guards. Refresh-token rotation, password-reset flow, rate limits, and sync conflict resolution remain to be implemented.
- No production database, Render service, or deployment is configured by this scaffold.

## Tests

```bash
pytest -q
```
