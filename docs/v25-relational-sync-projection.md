# QarzFy V25 Relational Sync Projection

Status: design gate; projection is not implemented by this document.

## 1. Current transport behavior

`POST /api/v1/sync/push` currently writes versioned JSON documents to `sync_records`, `sync_changes`, and `sync_operations`. The dashboard and existing REST endpoints read the relational domain tables. A successful transport acknowledgement therefore does not yet mean that a client, transaction, product, cash entry, or employee is visible in the business application.

Do not enable Android background ledger sync until this projection is implemented and tested.

## 2. Stable identity

The canonical transport identity is:

`(store_id, entity_type, local_id)`

It must remain unique and tenant-scoped. Do not trust a client-supplied server UUID or store ID.

| Sync entity | Relational target | Current identity coverage | Required action |
|---|---|---|---|
| client | clients | `clients.legacy_id` | Resolve/create by store + legacy_id |
| transaction | transactions | `transactions.legacy_tx_id` and idempotency_key | Resolve client_local_id within same store; use deterministic idempotency key derived from store/entity/local ID |
| product | products | no legacy local ID | Add nullable local ID and unique store-scoped constraint in a new migration |
| cash_entry | cash_entries | no legacy local ID | Add nullable local ID and unique store-scoped constraint in a new migration |
| employee | employees | `employees.legacy_id` | Resolve/create by store + legacy_id |

Existing rows with NULL legacy IDs remain valid. New sync-created rows must always have a stable local ID.

## 3. Projection transaction boundary

For each accepted operation, in one database transaction:

1. Lock the store row and resolve the current SyncRecord version.
2. Verify operation idempotency and expected version.
3. Validate and normalize the entity payload.
4. Resolve or mutate the relational domain row using both store_id and local_id.
5. Write/update SyncRecord.
6. Append SyncChange and SyncOperation receipt.
7. Commit once.

If domain projection fails, none of the domain row, sync document, change event, or operation receipt may commit. A rejected operation must return a clear error and must not advance the cursor.

## 4. Entity-specific invariants

### Client
- Name, phone, address, folder, due date, supplier classification, and note map to Client.
- Opening balances are separate rows by currency (UZS and USD); never sum unlike currencies.
- Opening balances are import/opening facts, not mutable profile fields. Create them only once per client/currency. A later client profile update must not rewrite an existing opening balance.
- A client delete is a soft archive only when no financial history would be hidden. Do not hard-delete a client referenced by transactions or opening balances.

### Transaction
- Require `client_local_id`; resolve it only within the current store.
- Reject the operation if the client has not been projected yet. The Android outbox must enqueue client creation before its transactions.
- Transactions are append-only. No update or delete operation is permitted.
- Preserve amount, currency, kind, note, due date, status, supplier flag, occurred_at, and original person snapshots.
- Use a deterministic idempotency key based on the scoped local identity. Replaying the same operation must not create a second debt/payment.

### Product
- Preserve name, barcode, unit, quantity, cost price, sale price, currency, supplier, and active status.
- Product delete is a soft archive; do not physically delete historical inventory rows.
- Stable local ID is required before projection can be implemented safely.

### Cash entry
- Cash entries are append-only. No update or delete operation is permitted.
- Preserve amount, currency, direction, category, payment type, occurred_at, note, and creator label.
- Stable local ID is required to prevent duplicate cash movements on retries.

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

## 7. Required regression tests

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

## 8. Release gates

1. Add product/cash local identity columns with a new Alembic migration.
2. Implement projection helpers and integrate them inside the push transaction.
3. Add tests above using isolated test database fixtures.
4. Run backend CI and APK CI on the same feature-branch commit.
5. Only then implement Android outbox enqueue hooks and WorkManager.
6. Keep V24 local data and PythonAnywhere subscription sync untouched until an owner-approved migration rehearsal passes.
