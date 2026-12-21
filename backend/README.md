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

Set `DATABASE_URL` to a PostgreSQL connection string using the `postgresql+asyncpg://` scheme. Application requests use asyncpg; Alembic's online migration runner uses psycopg.

```bash
alembic upgrade head
```

The application does not create tables at startup. The initial migration creates tables from the declared SQLAlchemy metadata. Review schema changes and back up any database before applying migrations.

## Implemented API routes

- `POST /api/v1/auth/register` — create an owner account and its first store.
- `POST /api/v1/auth/login` — authenticate by phone and password; users with multiple store memberships must select a store.
- `GET /api/v1/members` — owner/manager view of store memberships.
- `POST /api/v1/members` — owner creates manager, cashier, or employee account.
- `PATCH /api/v1/members/{id}/block` — owner blocks/unblocks a member.
- `GET /api/v1/clients`, `GET /api/v1/clients/{id}`, `POST /api/v1/clients`.
- `POST /api/v1/transactions/debt`, `POST /api/v1/transactions/payment`, `GET /api/v1/transactions`.

Debt/payment requests require an `Idempotency-Key` header.

## Security notes

- Set a unique, randomly generated `JWT_SECRET` (32+ characters) in deployment environment variables.
- Never commit real secrets or a populated `.env`.
- Tenant context comes from the verified token and active membership; handlers scope data by `TenantContext.store_id`.
- Only the owner can create or block employee memberships. Managers can view memberships but cannot grant elevated roles.
- Fine-grained permission JSON is stored but not yet enforced by endpoint guards.
- No production database, Render service, or deployment is configured by this scaffold.

## Tests

```bash
pytest -q
```
