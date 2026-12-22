# QarzFy V24 to V25 field mapping

Status: source-code mapping only. No customer database rows were inspected or exported.

## V24 SQLite source

Database: `qarzfy_master_permanent.db`, schema version 5.

| V24 table | Local primary key | Fields observed in Android source |
|---|---|---|
| `clients` | `id` | name, phone, bal_usd, bal_uzs, folder, due_date, created_at, is_supplier, address |
| `transactions` | `id` | tx_id, kind, person_name, person_phone, amount, currency, date, due_date, note, status, is_supplier |
| `products` | `id` | name, barcode, qty, unit, cost_price, sale_price, currency, supplier |
| `kassa` | `id` | type, category, amount, currency, pay_type, date, note, creator |
| `employees` | `id` | name, phone, role, salary_type |
| `users` | `phone` | password, store_id, store_name, store_address, store_category, currency, sub_expiry |

## V25 mapping requirements

| V24 data | V25 target / required extension | Migration rule |
|---|---|---|
| Client identity | `clients.legacy_id` | Preserve the original numeric ID as a namespaced string; never use it as a V25 UUID. |
| Client name / phone | `clients.name`, `clients.phone` | Trim only surrounding whitespace; do not merge same-name people automatically. |
| Supplier flag | Client classification field | Add an explicit customer/supplier classification; do not infer it from transaction text. |
| Address / folder / due date | Client profile fields | Preserve the original values; add columns before import. |
| USD and UZS balances | `client_opening_balances` (one row per client and currency) | Keep currencies separate. Preserve the source decimal text in `legacy_amount_text`; do not convert through binary floating point. |
| Transaction ID / kind | Transaction legacy ID and type | Preserve `tx_id` and original kind; do not regenerate random IDs during import. |
| Person reference | Stable client legacy reference | Resolve by verified legacy client ID or an explicit reconciliation choice, not by name alone. |
| Amount / currency / dates / status | Financial transaction fields | Preserve amount representation only after confirming V24 formatting/scale from code; never assume cents or whole units. |
| Product barcode / supplier / unit / quantity / prices | Product fields | Extend V25 product model before import; preserve currency per product. |
| Cash type / payment type / creator / date | Cash ledger metadata | Preserve original direction and payment labels; normalize only through an explicit mapping table. |
| Employee role / salary type | Employee and membership fields | Keep salary metadata separate from access-control role. Require owner review of permission mapping. |
| User/store metadata | Store and owner membership | Never migrate the V24 password into V25. Owner creates or links a V25 account and verifies the destination store. |

## Current V25 schema coverage

Migration `0004_v24_field_coverage` and the SQLAlchemy models now include the V24 profile fields: client address/folder/due date/supplier classification; currency-specific opening-balance rows; transaction legacy ID, person snapshots, event/due dates, status, currency and supplier flag; product barcode/cost price/currency/supplier; cash payment type/event date/creator label/currency; employee salary type; and store address/category. Legacy IDs are unique within a store where applicable. Opening balances are represented separately by currency rather than mixed into the ordinary transaction amount.

This is schema coverage only. The current sync transport still stores versioned JSON documents in sync tables; it does not yet project them into the relational tables used by the dashboard. Payload validation is an early guard, not a substitute for the final domain schema or import mapping. V24 numeric scale and date parsing must be verified against source behavior before any import.

## Migration gates

1. Add missing V25 columns and immutable legacy-ID uniqueness constraints.
2. Build a read-only V24 export/preview from a disposable database copy.
3. Confirm numeric scale and transaction-kind semantics from the Android source before conversion.
4. Import into a staging store using deterministic idempotency keys.
5. Reconcile client counts, transaction counts, product counts, cash totals, and opening balances separately for UZS and USD.
6. Obtain explicit owner approval before enabling production sync.
