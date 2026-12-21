# QarzFy V25 Android Offline Sync Contract

Status: implementation contract only. No Android database or network behavior is changed by this document.

## 1. Safety invariants
- V24 remains local-first. A local write must commit successfully before any network request is attempted.
- Existing qarzfy_master_permanent.db and its rows must never be deleted, recreated, or overwritten by a failed sync.
- Do not reuse the V24 PythonAnywhere subscription/admin endpoints as V25 ledger endpoints.
- Do not upload existing V24 data automatically. First provide a migration preview, explicit owner confirmation, and a verified backup.
- Every server mutation must be idempotent. Retrying a request must not create a second debt, payment, or cash movement.
- Every server read and write is scoped from the authenticated membership; the Android client must not choose or override a store_id for authorization.
- Server responses must not blindly replace local rows. Reconciliation must be explicit and conflict-aware.

## 2. Existing V24 SQLite data model
The current Android database helper uses database name qarzfy_master_permanent.db, SQLiteOpenHelper schema version 5.

Tables currently created by the app:
- users: local account and store metadata.
- clients: local numeric ID, name, phone, USD/UZS balances, folder, due date, created timestamp, supplier flag, address.
- transactions: local numeric ID, transaction ID, kind, person name/phone, amount, currency, date, due date, note, status, supplier flag.
- products: local numeric ID, name, barcode, quantity, unit, cost/sale price, currency, supplier.
- kassa: local numeric ID, type, category, amount, currency, payment type, date, note, creator.
- employees: local numeric ID, name, phone, role, salary type.

V25 migration must be additive. Use a database version bump and CREATE TABLE IF NOT EXISTS for sync metadata. Do not change or reinterpret existing primary keys.

## 3. Required V25 API contract before Android integration
The current V25 backend has authentication, clients, debt/payment, products, cash, and reports routes. It does not yet expose a complete offline synchronization protocol. The following endpoints are required before wiring WorkManager:

### Push
POST /api/v1/sync/push
- Requires a valid access token.
- Accepts a bounded batch of pending operations.
- Each operation carries a stable UUID operation_id, entity type, operation type, local entity ID, client-generated timestamp, and payload.
- Server stores operation receipt and result atomically with the business mutation.
- Repeated operation_id with the same payload returns the original result; the same ID with a different payload returns HTTP 409.
- Response reports each operation independently: accepted, already_applied, conflict, or rejected, with server entity ID and actionable error details.
- A batch failure must not silently discard operations that were not processed.

### Pull
GET /api/v1/sync/pull?cursor=<opaque-cursor>&limit=<bounded-limit>
- Returns changes visible to the authenticated store membership only.
- Uses a stable opaque cursor; timestamps alone are not sufficient for reliable pagination.
- Includes tombstones or explicit archival events so deleted/archived records can be reconciled without destructive guessing.
- Returns a next cursor and has_more flag.
- Pull must be repeatable and safe to retry.

### Device registration
POST /api/v1/sync/devices
- Registers a stable installation UUID and app version.
- Does not use hardware identifiers.
- Allows the owner to revoke a lost device without affecting other devices.

## 4. Data contract gaps to close on the backend
The Android V24 ledger contains fields that are not represented in the current V25 API models. Before sync implementation, add and validate:
- Client fields: legacy_id, supplier/customer classification, address, folder, due date, created timestamp, opening balances per currency.
- Transaction fields: legacy transaction ID, currency, date, due date, status, supplier flag, original kind, note, and stable idempotency key.
- Product fields: legacy ID, barcode/SKU, cost price, sale price, currency, quantity, unit, supplier.
- Cash fields: legacy ID, payment type, date, creator label, note, category, direction, currency.
- Employee records and role/permission mapping, if employee data is part of migration.

Money must be represented with decimal-safe numeric values and an explicit currency. Never combine USD and UZS balances into one number. Opening balances should be represented as explicit opening-balance ledger entries, not silently inferred from the latest balance.

## 5. Local outbox design
Add a separate sync_outbox table in a future additive SQLite migration:
- operation_id TEXT PRIMARY KEY — UUID generated once when the local change is committed.
- entity_type TEXT NOT NULL
- entity_local_id TEXT NOT NULL
- operation_type TEXT NOT NULL
- payload_json TEXT NOT NULL
- created_at TEXT NOT NULL
- attempt_count INTEGER NOT NULL DEFAULT 0
- next_attempt_at INTEGER NOT NULL DEFAULT 0
- state TEXT NOT NULL DEFAULT 'pending'
- last_error TEXT
- server_entity_id TEXT

The business-row mutation and outbox insert must run inside the same SQLite transaction. Do not create outbox records for read-only operations. Do not mark an operation complete until the server confirms it or returns the original idempotent result.

## 6. Android worker behavior
- Use WorkManager unique work with network-connected constraints.
- Retry transient network errors with exponential backoff.
- Treat authentication expiry separately: pause the queue and request re-authentication; never loop retries with an invalid token.
- Process bounded batches in creation order where dependencies require it (for example, create client before its transactions).
- Never block the UI thread.
- Surface sync state: pending count, last successful sync, and actionable failure reason.
- Keep existing V24 subscription/admin polling isolated until its replacement is separately tested.

## 7. Safe V24-to-V25 migration
1. Create and verify a byte-for-byte backup of the local SQLite database.
2. Produce a local-only preview with counts by table, currency, and record category; do not transmit data.
3. Validate orphan transactions, duplicate people, unsupported currencies, and balance reconciliation.
4. Let the store owner explicitly confirm the destination account/store.
5. Import into a staging store using stable legacy IDs and idempotency keys.
6. Compare record counts and per-currency balances before and after import.
7. Keep the original local database unchanged until the owner verifies the staging import.
8. Enable background sync only after the import and reconciliation are accepted.

## 8. Release gates
Android integration is not ready until:
- Push/pull/device APIs and their automated tests exist.
- Backend data models preserve the V24 fields needed by the app.
- Tenant isolation and role permissions are tested for every sync path.
- Duplicate delivery, interrupted batches, offline edits, token expiry, clock skew, and conflict cases are tested.
- A migration rehearsal proves the original V24 database remains intact.
- A debug APK is built and manually exercised on a test device before any production rollout.

## 9. First backend sync transport implementation

The feature branch now contains an initial tenant-scoped sync transport layer:

- POST /api/v1/sync/devices registers an installation UUID for the authenticated user and store.
- GET /api/v1/sync/devices lets the store owner inspect registered devices.
- POST /api/v1/sync/devices/{device_id}/revoke lets the owner revoke a lost device; subsequent push and pull calls are denied.
- POST /api/v1/sync/push accepts up to 100 operations, with stable operation UUIDs, entity allowlisting, expected-version checks, and per-operation results.
- GET /api/v1/sync/pull requires the registered device_id and uses an opaque Base64URL cursor, bounded pages, and tombstones.
- Device revocation is enforced for both push and pull requests.
- Each operation payload is capped at 64 KiB. Cashiers can sync only payment transactions and cash entries; employee sync writes are disabled until fine-grained permissions are enforced. Financial transaction and cash-entry records are append-only.
- Operation receipts are stored with a canonical request hash. Reusing an operation UUID with a changed payload returns a conflict.
- Writes are serialized per store so the monotonically increasing pull sequence cannot skip an earlier uncommitted change.

**Important limitation:** this first transport layer stores versioned sync documents in dedicated sync tables. It does not yet project those documents into the relational clients, transactions, products, cash, or employee tables used by the existing web dashboard and REST endpoints. It is therefore an API foundation, not a completed production ledger synchronization release. Android must not enable automatic migration or background ledger sync until the domain projection, field mapping, currency validation, and end-to-end tests are completed.


## 10. Android database migration status

The Android feature branch now bumps the SQLiteOpenHelper schema version from 5 to 6 and creates only additive metadata tables:

- `sync_outbox`: durable pending-operation queue with stable operation UUIDs, expected versions, retry metadata, and error state.
- `sync_entity_map`: maps unchanged V24 local IDs to server entity IDs and server versions.
- `sync_metadata`: stores sync cursor/device metadata.

These tables are created with `CREATE TABLE IF NOT EXISTS` inside the existing schema creation path. The existing `users`, `clients`, `transactions`, `products`, `kassa`, and `employees` tables are not dropped, renamed, rewritten, or re-keyed.

**Current state:** selected Android write paths now append new V25 operations to `sync_outbox` (see section 12). No worker sends ledger data, no V25 endpoint is called by the Android app, and no existing V24 records are backfilled. The database schema change and outbox capture still require a debug APK build and a migration rehearsal against a disposable copy before release.


## 11. Sync payload validation hardening

The backend now rejects transaction kinds other than `debt` and `payment`, and cash directions other than canonical `in` and `out`. Android/localized labels must be converted to these canonical values before enqueueing an operation. Financial amounts and prices are validated against two decimal places and the Numeric(18,2) range; product quantity permits three decimal places to match Numeric(18,3). Currency is restricted to UZS and USD. Optional note, due-date, barcode, supplier, phone, and salary-type fields are length-checked.

Automated tests cover invalid transaction kinds, invalid cash directions, money precision, and product quantity precision. This hardening validates payload shape only; it does not complete relational projection or prove end-to-end sync correctness.

## 12. Initial Android outbox capture (in progress)

The Android feature branch now writes initial V25 outbox operations for newly created/changed records through these database helper paths:

- Client upserts from direct client save and debt/payment flows. The payload carries profile metadata and deliberately leaves opening balances empty; the current local balance can include historical transactions and must not be re-imported as an opening balance without reconciliation.
- Debt/payment transactions created through the central transaction insert helper. Local labels are normalized to backend values (Chiqim becomes debt; Kirim becomes payment), and the transaction payload references the client's unchanged SQLite ID.
- Newly added products.
- Newly added cash entries, including the automatic cash mirror created for a payment.
- Newly added employees, using the local numeric ID as the stable legacy ID.

Pending mutable client/product/employee upserts are coalesced before transmission, and the last acknowledged server version is read from sync_entity_map when a new operation is created. Financial transaction and cash-entry operations remain separate append-only records.

**Current limitation:** this is only the first capture layer. Some legacy mutation paths (profile edits, bulk import/restore, product stock edits, transaction status/reversal and other direct SQL writes) still need explicit mapping. The current implementation does not yet provide the end-to-end SQLite transaction guarantee for every business write plus outbox insert. No WorkManager sender, V25 authentication flow, device registration UI, pull reconciliation, or automatic upload is enabled. Existing V24 records are not backfilled. Do not enable production sync until these gaps are closed and tested on a disposable database copy.

## 13. Expanded legacy write-path coverage

A follow-up pass added outbox capture to additional V24 helper methods:

- Client profile updates enqueue the resulting client profile.
- The legacy insert-or-update client helper enqueues the affected client.
- The legacy direct transaction insert helper enqueues the transaction.
- The legacy direct cash insert helper enqueues the cash entry.

The capture is still incomplete. The older destructive history-reset and registry-delete paths intentionally have no V25 mapping: the V25 ledger is append-only and cannot safely mirror local hard deletion. Status changes and balance adjustments in older flows also need an explicit event/reversal contract before they can be synced. Product edits/stock changes and employee edits/deletes still need coverage. Core database-helper paths (client upsert, debt/payment insert, combined client+transaction+payment-cash flow, client profile update, legacy client/transaction/cash insert helpers, product add, cash add, and employee add) now wrap their business-row mutation and outbox insert in a SQLite transaction. Older destructive/reset and bulk-edit flows remain outside this guarantee and are not safe to sync. Background upload remains disabled.
## 14. Android outbox state API

The local database helper now exposes queue operations for a future worker:

- Read a bounded batch of due pending operations in creation order.
- Count pending operations.
- Persist retry attempt count, next-attempt timestamp, and a bounded error message.
- Mark an operation as conflict for user-visible resolution rather than silently dropping it.
- Acknowledge accepted/already-applied operations and persist the returned server version in sync_entity_map in one SQLite transaction.
- Read and persist the opaque pull cursor in sync_metadata.

The backend push response currently returns operation_id, status, entity_type, local_id, version, and error; it does not return a server entity ID. The local acknowledgement API therefore records the version and leaves server_entity_id null. The future worker must map only accepted and already_applied to acknowledgement, conflict to the conflict state, and transient HTTP/network failures to retry. It must preserve per-operation results from partial batches.

**Still not implemented:** network client, token storage/login, device registration, WorkManager scheduling, pull reconciliation, or UI for conflicts/pending counts. Do not enable automatic sync yet.


## 15. Device authorization regression coverage

The PostgreSQL integration suite now also verifies the device authorization boundary:

- A revoked installation cannot push operations.
- A revoked installation cannot pull changes.
- A device registered to a different user in the same store cannot be used by the current authenticated user for either push or pull.
- These checks are enforced server-side using the authenticated user, tenant store, device UUID, and revocation state; the Android client cannot override those identities in the request.

The tests run against the disposable PostgreSQL service in GitHub Actions. They do not connect to or modify a hosted database.

## 16. Current Android integration gate

The next Android phase must be implemented in this order:

1. Add a dedicated V25 session store for the access token, selected store ID, and stable random installation UUID. Keep credentials out of the V24 SQLite ledger and never log tokens.
2. Add an explicit V25 sign-in/store-selection screen. Do not silently reuse V24 local PIN/password data as a server credential.
3. Register the installation through `POST /api/v1/sync/devices` after successful V25 authentication.
4. Implement a WorkManager sender that reads bounded outbox batches, sends `POST /api/v1/sync/push`, and acknowledges only `accepted` and `already_applied`. Mark `conflict` and `rejected` for user review; retry only transient transport/server errors.
5. Implement pull reconciliation separately. The server's pull change object contains sequence, entity_type, local_id, version, payload, and is_deleted; it does not return a separate server entity ID. Do not invent one in the client map.
6. Keep the worker disabled until sign-in, device registration, push response handling, pull reconciliation, token expiry, and offline/retry tests pass.

**Release status:** Backend sync endpoints and relational projection are implemented and covered by the backend CI suite. Android outbox capture and state helpers exist, but V25 sign-in, token persistence, device registration UI, WorkManager transport, and pull reconciliation are not yet integrated. The successful Debug APK build verifies compilation only; it is not evidence of on-device sync correctness.
