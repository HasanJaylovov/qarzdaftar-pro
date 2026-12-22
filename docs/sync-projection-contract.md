# QarzFy V25 Sync Projection Contract

Status: implementation specification; not enabled in production.

## Purpose

A successful /sync/push operation must update both the versioned sync log and the relational domain tables used by the dashboard. These writes must happen in the same database transaction. A sync operation must never be reported as accepted if its domain projection fails.

## Identity mapping

Use the tenant-scoped key (store_id, entity_type, local_id) as the stable identity for every synced entity. Do not trust a client-supplied server UUID.

- Client: persist local_id in clients.legacy_id.
- Product: add a nullable legacy_id column and a unique (store_id, legacy_id) constraint.
- Employee: persist local_id in employees.legacy_id; if a payload legacy ID is supplied, require it to match local_id.
- Transaction: persist local_id in transactions.legacy_tx_id.
- Cash entry: add a nullable legacy_id column and a unique (store_id, legacy_id) constraint.

The database uniqueness constraints are the final guard against duplicate local entities. All lookups must include store_id.

## Entity projection

### Client

Map name, phone, note, address, folder, due date and supplier flag. Create or update separate ClientOpeningBalance rows for UZS and USD; never aggregate currencies. Opening-balance updates must be treated as a controlled profile replacement, not as cash or a financial transaction.

Client deletion must be a soft delete. Add clients.is_active and set it false. Do not physically delete a client that may have financial history.

### Product

Map name, barcode, unit, quantity, cost price, sale price, currency and supplier. Delete means is_active = false; it must not remove historical inventory or sales references.

### Employee

Map name, phone, role and salary type. Delete means is_active = false. Employee sync must not create or modify authentication users or memberships.

### Transaction

Transactions are append-only. Resolve client_local_id to an active Client in the same store. If the client has not synced yet, reject the operation with a retryable dependency error; do not create a transaction with a guessed client or a cross-store reference.

Map amount, currency, kind, note, due date, status, supplier flag, timestamp and the original local transaction ID. Use operation_id as the idempotency key. The same transaction must never be inserted twice.

### Cash entry

Cash entries are append-only. Map amount, currency, direction, category, note, payment type, occurred-at and creator label. Use operation_id as the idempotency key; preserve the local ID separately for entity identity.

## Delete policy

- Client, product and employee: soft delete only.
- Transaction and cash entry: reject delete and update operations.
- Unknown entity types: reject before indexing permission maps or writing records.
- A delete must never erase a financial audit trail.

## Atomic push sequence

For each operation, inside one transaction:

1. Lock the store row to serialize the store's change sequence.
2. Check operation idempotency and request hash.
3. Check current sync-record version.
4. Resolve and validate tenant-scoped dependencies.
5. Apply the domain projection.
6. Write/update SyncRecord.
7. Append SyncChange.
8. Store SyncOperation result.
9. Commit once.

If any step fails, roll back all writes for that operation. A dependency failure must not be recorded as an accepted operation. Replays with the same operation ID and identical payload return already_applied; reuse with a different payload returns conflict.

## Required integration tests

- Duplicate operation replay does not duplicate domain rows.
- Reusing an operation ID with a different payload conflicts.
- Two stores can use the same local ID without seeing each other's rows.
- A transaction referencing a missing client is rejected without writing a sync record.
- A transaction referencing a client in another store is rejected.
- Client opening balances retain UZS and USD separately.
- Financial transaction and cash-entry update/delete are rejected.
- Soft deletes hide clients/products/employees without removing history.
- Projection failure rolls back SyncRecord, SyncChange and SyncOperation together.
- Pull cursor still advances across changes hidden by role-based visibility.

## Rollout gate

Do not enable Android outbox uploads or run V24 imports until the projection is implemented, migration is reviewed, integration tests pass, and a staging-only migration rehearsal confirms row counts and balances. No production database migration or deployment is authorized by this document.
