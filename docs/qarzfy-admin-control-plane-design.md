# QarzFy Developer Admin ↔ V25 Control-Plane Integration

## Status

Design-only checkpoint. This document does not change the existing PythonAnywhere application, its SQLite database, credentials, Render services, or Neon data.

## Confirmed source facts

The user confirmed that the uploaded `qarzfy_admin.db` is a copy of the live PythonAnywhere Developer Admin database.

The inspected SQLite schema contains:

- `stores(store_id, store_name, phone, password, category, telegram_channel, active, expiry_millis, created_at)`
- `settings(key, value)`
- `chats(id, store_id, sender, message, time)`

The schema inspection was read-only. No row values were inspected or modified.

The repository's current `server.py` uses a different SQLite filename and a different `stores` schema (`is_active`, `expires_at` rather than `active`, `expiry_millis`; no password/category/telegram_channel columns). It must not be pointed at the uploaded live database as-is.

## Non-negotiable constraints

1. Preserve the current PythonAnywhere Developer Admin UI and its existing login/password. Never reset, replace, or recreate credentials.
2. Do not expose the admin login/password to Render, Neon, web clients, or Android.
3. Do not expose legacy admin mutation routes directly to V25 clients.
4. Use a separate, high-entropy machine-to-machine credential for API calls, stored only in server environment variables. This credential is not the human admin password.
5. Do not share or mount the SQLite file from Render. PythonAnywhere remains the only service that reads/writes its SQLite database.
6. Keep V24 local SQLite data untouched. No V24 import, migration, or production rollout without explicit approval.
7. Build and verify in staging first. No production deploy or production DB changes without separate explicit approval.

## Target architecture

```text
Existing PythonAnywhere Developer Admin UI
            |
            | existing human login (unchanged)
            v
PythonAnywhere application + existing SQLite DB
            ^
            | authenticated server-to-server control-plane API
            |
Render V25 API  <---- Web V25
       ^
       |
       +------------ Android V25

Neon V25: tenant/business data + external control-plane ID mapping
```

The existing admin panel remains the only Developer Admin interface. Web and Android call Render V25 only. Render validates user access and consults the PythonAnywhere control plane for subscription/activation state using a service credential.

## Proposed control-plane API contract (not implemented yet)

All endpoints below are proposals. Exact paths and payloads must be reconciled with the deployed PythonAnywhere application source before implementation.

- `POST /internal/v1/stores`: idempotently register a V25 store and return its canonical legacy `store_id`.
- `GET /internal/v1/stores/{store_id}/subscription`: return `active` and `expiry_millis` (plus safe display metadata only).
- Optional internal callback/event endpoint: notify Render after a Developer Admin activation/block action, if reliable event delivery can be added without changing the existing UI workflow.

Authentication: a dedicated service bearer token (or equivalent signed request scheme), compared server-side using constant-time comparison. Require HTTPS. Never return password fields or settings values. Apply strict input validation, request size limits, rate limiting, and audit logging. Do not trust a client-supplied store ID without validating its mapping.

## Data mapping

V25 currently creates a UUID `Store.id` in Neon. The control plane uses string IDs such as `QD-...`. A durable mapping is required, for example:

- `Store.id` — existing V25 UUID primary key
- `Store.external_admin_store_id` — nullable unique string, populated with the canonical PythonAnywhere store ID
- `Store.subscription_status_checked_at` — timestamp for last successful status reconciliation (optional)
- `Store.subscription_active` / `subscription_expires_at` — optional cached subscription fields, only if the API's consistency and outage policy are explicitly defined

Prefer a separate mapping/subscription table if this avoids mixing operational store state with billing state. The exact migration must be reviewed against the current Alembic history before implementation.

## Registration and consistency rules

1. Validate registration data in Render.
2. Create or reserve the canonical PythonAnywhere store record through an idempotent API operation.
3. Persist the returned `QD-...` ID against the V25 UUID in Neon.
4. If step 3 fails after step 2 succeeds, retry using the same idempotency key; never create a second legacy store.
5. Login and privileged operations must reject blocked/expired stores according to a documented policy.
6. If PythonAnywhere is temporarily unavailable, fail closed for new registrations and define a short-lived, bounded cache policy for existing sessions. Do not silently treat an unknown subscription as active.
7. Reconcile subscription state on login and at a bounded interval; do not poll PythonAnywhere on every ordinary ledger request.

## Security and compatibility review required before coding

The live admin login mechanism has not yet been identified. It may be an application-level login or hosting-level HTTP Basic Authentication. The deployed app source and WSGI configuration are required to establish this safely.

Required source files:
- The exact deployed PythonAnywhere application entry file (`app.py`, `server.py`, or equivalent).
- `wsgi.py`.
- Any authentication/helper module imported by the app (secrets and credential values removed).

Do not infer the live implementation from the repository's older `server.py`.

## Acceptance criteria

- Existing admin URL and login work exactly as before.
- Existing store records, settings, chats, and passwords are unchanged.
- No admin credential appears in Render/Neon/client configuration or logs.
- Only the dedicated service credential can call internal API routes.
- Store creation is idempotent across retries.
- Admin activation/block actions are reflected by V25 within the documented reconciliation window.
- Expired or blocked subscriptions cannot continue using V25 beyond the documented policy.
- Web and Android use the same V25 subscription decisions.
- Automated tests cover unauthorized API calls, invalid store IDs, duplicate registration, API timeout, stale cache, active/expired/blocked stores, and mapping failures.
- Staging verification completes before any production change.

## Source audit from the uploaded PythonAnywhere application archive

The uploaded archive contains `flask_app.py`, `qarzfy_admin.db`, and `qarzdaftar.db`. The source was inspected locally; no live PythonAnywhere session was opened and no database writes were made.

Confirmed security findings in the uploaded `flask_app.py`:

- Flask `app.secret_key` is hard-coded in source. Move it to a high-entropy environment variable and rotate the exposed value before deployment; preserve existing admin login credentials.
- The Telegram bot token is hard-coded in source. Treat it as compromised, rotate it with BotFather, and load the replacement from an environment variable.
- `init_db()` inserts default admin settings when missing and unconditionally writes the configured Telegram admin ID to the settings table. Do not run this initializer as part of a read-only inspection or migration until its write behavior is corrected and reviewed.
- Store passwords are stored as plaintext in SQLite and selected into the Developer Admin dashboard response. The dashboard template displays them. A future security patch should stop displaying password values and plan a controlled password-hash migration separately; do not rewrite existing password rows as part of this integration.
- `/api/register_store` accepts client-provided store identifiers and credentials without machine-to-machine authentication. It can create or update a store record.
- `/api/status/<store_id>` is unauthenticated and returns subscription/payment display information. For unknown IDs it returns a trial response, so it must not be used as a trusted V25 authorization decision.
- `/api/chat/messages/<store_id>`, `/api/chat/send`, and `/store/<store_id>` expose or mutate chat data without a consistent authenticated tenant boundary.
- Admin mutation routes use GET for subscription extension and activation toggles, and the form routes shown in source do not implement CSRF protection.
- The `/store/<store_id>` page interpolates database-backed values into HTML without contextual escaping, creating an XSS risk.

### Required remediation sequence

1. Confirm the exact deployed source and WSGI entrypoint; the uploaded archive alone does not prove it is byte-for-byte identical to the running deployment.
2. Rotate the exposed Telegram bot token and replace the Flask session secret through PythonAnywhere environment configuration.
3. Add a dedicated server-to-server credential for internal V25 endpoints; never reuse the human admin password.
4. Add authenticated internal endpoints with strict schemas, idempotency, safe response fields, rate limits, and audit logging.
5. Remove password display from the admin UI without changing existing password values; design any password-hash migration as a separate, explicitly approved operation.
6. Add CSRF protection and change state-changing admin actions to POST, preserving the existing UI and login flow.
7. Test against a copy of the database first, then schedule a controlled production rollout with a verified backup and rollback plan.

The findings above are based on the uploaded source file, not a live production inspection. The current WSGI file and exact deployed code are still required before deployment.
