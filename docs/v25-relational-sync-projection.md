# QarzFy V25 Relational Sync Projection

Status: first implementation integrated on the feature branch; isolated database integration tests and current-commit CI are still release gates.

## 1. Current transport behavior

`POST /api/v1/sync/push` now projects validated operations into relational domain tables and writes the sync document, change-feed event, operation receipt, and audit row in the same per-operation transaction. The first implementation covers clients, transactions, products, cash entries, and employees. Projection failures are rejected or returned as conflicts and do not create a sync receipt or advance the record version.

Android background ledger sync must remain disabled until isolated database integration tests pass and the V24 outbox mapping is verified.

## 2. Stable identity

The canonical transport identity is:

`(store_id, entity_type, local_id)`

It must remain unique and tenant-scoped. Do not trust a client-supplied server UUID or store ID.

| Sync entity | Relational target | Current identity coverage | Required action |
|---|---|---|---|
| client | clients | `clients.legacy_id` | Implemented: resolve/create by store + legacy_id; archive via `is_active` |
| transaction | transactions | `transactions.legacy_tx_id` and idempotency_key | Implemented: resolve client_local_id within same store; idempotency key derives from the stable transaction local ID and is unique per store |
| product | products | `products.local_id` | Implemented in migration 0005; resolve by store + local_id |
| cash_entry | cash_entries | `cash_entries.local_id` | Implemented in migration 0005; append-only, resolve by store + local_id |
| employee | employees | `employees.legacy_id` | Implemented: resolve/create by store + legacy_id |

Existing rows with NULL legacy IDs remain valid. New sync-created rows must always have a stable local ID.

## 3. Projection transaction boundary

For each accepted operation, in one database transaction:

1. Lock the store row and resolve the current SyncRecord version.
2. Verify operation idempotency and expected version.
3. Validate and normalize the entity payload.
4. Resolve or mutate the relational domain row using both store_id and local_id.
5. Append the audit row.
6. Write/update SyncRecord.
7. Append SyncChange and SyncOperation receipt.
8. Commit once.

If domain projection fails, none of the domain row, sync document, change event, or operation receipt may commit. A rejected operation must return a clear error and must not advance the cursor.

## 4. Entity-specific invariants

### Client
- Name, phone, address, folder, due date, supplier classification, and note map to Client.
- Opening balances are separate rows by currency (UZS and USD); never sum unlike currencies.
- Opening balances are import/opening facts, not mutable profile fields. The projection creates them once per client/currency; a repeated identical value is accepted, while a changed value is rejected.
- A client delete is a soft archive only when no financial history would be hidden. The projection rejects archival when transactions or opening balances exist.

### Transaction
- Require `client_local_id`; resolve it only within the current store.
- Reject the operation if the client has not been projected yet. The Android outbox must enqueue client creation before its transactions.
- Transactions are append-only. No update or delete operation is permitted.
- Preserve amount, currency, kind, note, due date, status, supplier flag, occurred_at, and original person snapshots. Snapshot fields use the payload when supplied, falling back to the current client profile.
- Use a deterministic idempotency key based on the scoped local identity. Replaying the same operation must not create a second debt/payment.

### Product
- Preserve name, barcode, unit, quantity, cost price, sale price, currency, supplier, and active status.
- Product delete is a soft archive; do not physically delete historical inventory rows.
- Stable local ID is required; the nullable column and tenant-scoped unique constraint are present in migration 0005.

### Cash entry
- Cash entries are append-only. No update or delete operation is permitted.
- Preserve amount, currency, direction, category, payment type, occurred_at, note, and creator label.
- Stable local ID is required to prevent duplicate cash movements on retries; a repeated local ID is rejected as a conflict.

### Employee
- Preserve legacy ID, name, phone, role label, salary type, and active status.
- Employee records are not authenticated Membership records. Never grant login access or permissions by projecting an employee row.
- Delete is a soft archive.

## 5. Delete semantics

Financial records (`transaction`, `cash_entry`) cannot be deleted or updated. For client, product, and employee, delete means archive/deactivate in the relational table and emit a tombstone in SyncChange. Pull must return the tombstone to other devices. The server must reject deletes for unknown local identities rather than silently creating a deleted placeholder.

## 6. Authorization

- Tenant scope always comes from the authenticated Membership context.
- A client-provided store ID is never an authorization input.
- Keep the existing per-entity permission checks before projection.
- Cashiers may project payment transactions and cash entries only; they must not create debts, clients, products, or employee records.
- Employee data access and employee-row sync permissions must remain separately controlled.
- Pull filtering must use the same normalized transaction kind and explicit permission overrides as push.

## 7. Regression test coverage

PostgreSQL integration tests are now included in `backend/tests/test_sync_projection_integration.py`; the backend CI workflow provisions a disposable PostgreSQL 16 service. The workflow has not yet reported a run for the latest feature-branch commits, so this coverage is added but not yet verified by CI.

- New operation projects the expected relational row and sync document atomically.
- Same operation ID + same request returns already_applied and creates no duplicate.
- Same operation ID + changed payload conflicts.
- Same local ID + stale expected version conflicts.
- Same local ID in two stores never resolves across tenants.
- Transaction whose client local ID is absent is rejected without writing any partial row.
- Client opening balances remain distinct by currency and cannot be overwritten by profile updates.
- Duplicate transaction and cash-entry delivery never changes totals twice.
- Financial transaction/cash update and delete are rejected.
- Client/product/employee deletes archive and publish tombstones.
- Cashier cannot write unauthorized entities or debt transactions.
- Product/cash local-ID uniqueness is enforced per store.
- A failed projection leaves no SyncOperation receipt, SyncChange, SyncRecord mutation, or partial domain row.

## 8. Remaining release gates

1. Verify the PostgreSQL integration suite in GitHub Actions, then add route-level tests for same-operation replay, changed-payload conflicts, expected-version conflicts, and permission enforcement.
2. Run backend CI and APK CI on the same feature-branch commit; the latest commits do not yet have reported workflow runs.
3. Implement Android outbox enqueue hooks and WorkManager only after the integration tests pass.
4. Keep V24 local data and PythonAnywhere subscription sync untouched until an owner-approved migration rehearsal passes.
