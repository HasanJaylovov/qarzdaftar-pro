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

Health checks:
- `GET /health`
- `GET /api/v1/health`

## Implemented API routes

- `POST /api/v1/auth/register` — create an owner account and its first store.
- `POST /api/v1/auth/login` — authenticate by phone and password; users with multiple store memberships must select a store.
- `GET /api/v1/clients` and `GET /api/v1/clients/{id}` — list or read clients in the authenticated store.
- `POST /api/v1/clients` — create a client (owner/manager).
- `POST /api/v1/transactions/debt` — append a debt entry (owner/manager).
- `POST /api/v1/transactions/payment` — append a payment entry (owner/manager/cashier).
- `GET /api/v1/transactions` — list recent ledger entries in the authenticated store.

Debt/payment requests require an `Idempotency-Key` header so a retried mobile request does not create duplicate ledger entries.

## Database

The SQLAlchemy models are in `app/models.py`. The API deliberately does not create or migrate database tables at application startup. Alembic migrations must be reviewed and applied explicitly after a staging database exists.

Set `DATABASE_URL` to a PostgreSQL connection string using the `postgresql+asyncpg://` scheme.

## Security notes

- Set a unique, randomly generated `JWT_SECRET` (32+ characters) in the deployment environment.
- Never commit real secrets or a populated `.env`.
- Tenant context is resolved from a verified access token and an active, unblocked membership. API handlers use `TenantContext.store_id`; request-body tenant IDs are not accepted as authority.
- Financial records are append-oriented. Corrections should be represented as reversal/adjustment entries rather than destructive edits.
- Role checks are provided by `require_roles`; fine-grained permission JSON and staff management are not yet wired to endpoints.
- No production database, Render service, or deployment is configured by this scaffold.

## Tests

```bash
pytest -q
```
