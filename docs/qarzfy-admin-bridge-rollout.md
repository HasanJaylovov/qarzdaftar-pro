# QarzFy V25 ↔ PythonAnywhere Developer Admin bridge

## Current implementation boundary

The V25 backend receives a small authenticated HTTP client in
`app.services.legacy_admin`. It never opens, mounts, copies, or writes the
PythonAnywhere SQLite database. The existing Developer Admin remains the
subscription source of truth.

The additive Alembic revision `0007_legacy_admin_bridge` adds nullable fields
to V25 `stores` for the canonical legacy store ID and a bounded subscription
cache. It does not import legacy customers, passwords, stores, or transactions.

## PythonAnywhere API contract (must be deployed separately)

All routes require HTTPS and:
`Authorization: Bearer <QARZFY_INTERNAL_API_TOKEN>`.

### POST /internal/v1/stores

Request JSON:

```json
{
  "external_ref": "V25-store-UUID",
  "store_name": "Store name",
  "phone": "+998...",
  "category": "Umumiy"
}
```

The route must be idempotent on `external_ref`: retries return the same
canonical `store_id`, never create a duplicate. It may add a nullable
`external_ref` column to the legacy `stores` table after a verified backup.
It must not change the existing admin login, password, card settings, or
existing store records.

Response JSON: `{"store_id":"QD-..."}`.

### GET /internal/v1/stores/{store_id}/subscription

Response JSON contains only:
`{"active": true, "expiry_millis": 0}`.

The `active` value must be computed from both the legacy active flag and
expiry timestamp. Unknown IDs return 404; they must never receive a trial
subscription implicitly. Do not return phone numbers, passwords, settings,
or chat messages.

## Required Render environment variables

- `LEGACY_ADMIN_BASE_URL=https://hasanjaylovov.pythonanywhere.com`
- `LEGACY_ADMIN_API_TOKEN` — same random token as PythonAnywhere private config.

Never put the token in Git, frontend bundles, logs, or user-visible responses.
Do not reuse the Flask session secret as the service token.

## Rollout sequence

1. Back up the PythonAnywhere app files and `qarzfy_admin.db`.
2. Deploy and verify the two PythonAnywhere internal routes with a disposable
   staging store; do not change existing records.
3. Configure the two Render staging variables.
4. Apply revision `0007_legacy_admin_bridge` only to the Neon staging branch.
5. Integrate registration/login subscription checks and test retries, expired,
   blocked, unknown, and unavailable states.
6. Only after explicit approval, plan production backup, migration, and deploy.

No production migration or deployment is authorized by this document.
