# QarzFy V25 Online — Architecture and Migration Plan

## Scope

Build an online-capable version of the existing QarzFy Android application while preserving the current V24 local-first workflow. Work is confined to `feature/qarzfy-v25-online`. Do not merge to `main`, deploy to production, alter existing Render services, or migrate production data without explicit approval.

## Verified V24 baseline

- Android application ID: `uz.qarzdaftar.pro`
- Android source: `app/src/main/java/uz/qarzdaftar/pro/MainActivity.kt`
- Local database: `qarzfy_master_permanent.db`, SQLiteOpenHelper schema version 5
- Existing local tables: `users`, `clients`, `transactions`, `products`, `kassa`, `employees`
- Existing remote integrations use a PythonAnywhere base URL for subscription status, chat, store registration, and remote admin sync.
- The repository also contains a Flask `server.py` that stores subscription/store records in a local SQLite file. It is not a multi-tenant debt-ledger backend.
- Existing APK workflow currently runs on pushes to `main`; do not change its production behavior as part of the initial scaffold.

## Target architecture

- Android: retain SQLite as the offline cache and continue supporting offline data entry.
- API: new Python FastAPI service, PostgreSQL access through SQLAlchemy 2 and Alembic migrations.
- Database: a new, separate Neon project for QarzFy V25. Do not reuse another product's database.
- Web: React + Vite dashboard, served separately from the API.
- Hosting: new Render services only; never repurpose existing TeacherHasan, Aptis, or other Render services.
- Authentication: short-lived access JWT plus refresh-token rotation; passwords hashed with Argon2id.
- Tenant isolation: every business-owned record is scoped by `store_id`; the API derives tenant scope from the authenticated membership, never from a client-supplied store ID alone.

## Core PostgreSQL entities

- `stores`: business profile and subscription state.
- `users`: login identity, normalized phone, password hash, active/blocked state.
- `memberships`: user-to-store relationship, role, and membership status.
- `roles` / `permissions`: owner, manager, cashier, employee defaults plus per-store permission overrides.
- `clients`: customers and suppliers, balances, contact details, folder, due date.
- `transactions`: debt, repayment, supplier, and status history; retain a stable client-generated transaction UUID for idempotent sync.
- `products`: inventory items and stock quantity.
- `cash_entries`: cash inflow/outflow, category, payment type, creator.
- `employees`: employee profile and payroll settings, linked optionally to a login membership.
- `audit_logs`: actor, action, entity, entity ID, timestamp, and safe change metadata.
- `sync_cursors` / `sync_operations`: per-device cursor and idempotency records for offline synchronization.
- `refresh_tokens`: hashed, revocable refresh-token records.

All tenant-owned tables must have a non-null `store_id`, indexes beginning with `store_id` for common access patterns, and foreign-key constraints that prevent cross-store references.

## Default roles

- Owner: full access, including store settings, staff management, subscriptions, and all financial data.
- Manager: customer/supplier records, debts, payments, cash, inventory, and reports; no owner transfer or subscription administration.
- Cashier: permitted payment and cash operations, with customer lookup as configured.
- Employee: only explicitly granted permissions.

Permission checks must be enforced in the API, not only hidden in the UI. Every sensitive mutation writes an audit log.

## API modules

- `/api/v1/auth`: register owner, login, refresh, logout, password reset.
- `/api/v1/stores`: current store profile and settings.
- `/api/v1/members`: invite/create staff, assign role, block/revoke access.
- `/api/v1/clients`: customer and supplier CRUD.
- `/api/v1/transactions`: debt and payment history.
- `/api/v1/products`: inventory CRUD.
- `/api/v1/cash`: cashbook entries and summaries.
- `/api/v1/reports`: tenant-scoped reports.
- `/api/v1/sync`: authenticated incremental pull/push with idempotency keys.
- `/api/v1/subscription`: subscription status and payment workflow.
- `/health`: readiness/liveness without exposing secrets or database details.

## Offline synchronization rules

1. The Android app continues writing to SQLite immediately while offline.
2. Each local mutation receives a UUID, device ID, and local timestamp.
3. Push requests are authenticated and idempotent; retries must not duplicate transactions or cash entries.
4. The server validates membership, tenant scope, permissions, and entity references before applying each operation.
5. Pull responses use a server cursor and return only records belonging to the authenticated store.
6. Financial transactions are append-only where possible. Corrections are represented by reversal/adjustment records rather than silent destructive edits.
7. Conflict behavior must be explicit per entity; balances should be derived/reconciled from the transaction ledger rather than overwritten by stale device totals.
8. A failed sync must never erase local records. Sync state and errors remain visible to the user.

## Migration strategy

- Do not migrate automatically on first login.
- Build an explicit, previewable V24 SQLite export/import flow.
- Validate record counts, currencies, balances, and transaction totals before import.
- Import into a staging store first; keep the original local database untouched until the user confirms a successful backup and validation.
- Preserve original local IDs as legacy IDs alongside new server UUIDs for traceability.

## Security requirements

- No default admin password, hardcoded bot token, payment card, or privileged Telegram ID in source code.
- Secrets only through Render environment variables.
- Restrict CORS to known web origins; require HTTPS.
- Rate-limit authentication and password-reset endpoints.
- Enforce tenant scope and permissions on every read/write route.
- Never expose database connection strings or stack traces to clients.
- The legacy Flask `/admin` route is unauthenticated and must not be exposed as the V25 admin panel.

## Delivery phases

1. **Baseline and contracts:** document V24 schema, current sync behavior, and API contracts.
2. **Backend foundation:** FastAPI app, configuration, health check, SQLAlchemy models, Alembic, tests.
3. **Identity and tenant security:** owner signup/login, store creation, memberships, role/permission enforcement, audit logs.
4. **Ledger APIs:** clients, transactions, products, cashbook, reports.
5. **Web dashboard:** login, overview, customer/debt/cash/inventory/staff pages.
6. **Android integration:** authenticated API client, offline outbox, incremental sync, migration preview.
7. **QA and staging:** isolated Neon staging database and new Render staging services; verify multi-tenant isolation and recovery.
8. **Release approval:** only after explicit approval, plan production migration and deployment.

## Current status

- Feature branch `feature/qarzfy-v25-online` exists.
- No backend, web app, Neon project, or Render service has been created yet.
- No production resource or existing service has been modified.
