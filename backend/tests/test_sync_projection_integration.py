import hashlib
import os
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import HTTPException
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import (
    AuditLog,
    Base,
    CashEntry,
    Client,
    ClientOpeningBalance,
    Employee,
    FinancialTransaction,
    Product,
    Store,
    SyncChange,
    SyncDevice,
    SyncEntityIdentity,
    SyncOperation,
    SyncRecord,
    User,
)
from app.sync_projection import project_sync_operation
from app.routers.sync import PushRequest, SyncOperationInput, push_changes, pull_changes
from app.tenancy import TenantContext


DATABASE_URL = os.getenv("TEST_DATABASE_URL")


@pytest_asyncio.fixture
async def db_session():
    if not DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")
    engine = create_async_engine(DATABASE_URL)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        store = Store(name="Integration Store", currency="UZS")
        user = User(
            phone=f"+998{uuid4().int % 10**9:09d}",
            full_name="Sync Integration",
            password_hash="test-hash",
        )
        session.add_all([store, user])
        await session.flush()
        await session.commit()
        yield session, store, user
        await session.rollback()
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
    await engine.dispose()


async def _project(session, store, user, *, entity_type, local_id, payload, action="upsert", device_id=None):
    operation_id = uuid4()
    await project_sync_operation(
        session,
        store_id=store.id,
        actor_user_id=user.id,
        operation_id=operation_id,
        device_id=device_id,
        entity_type=entity_type,
        local_id=local_id,
        action=action,
        payload=payload,
    )
    return operation_id


@pytest.mark.asyncio
async def test_projects_client_transaction_product_cash_and_employee(db_session):
    session, store, user = db_session
    await _project(
        session, store, user, entity_type="client", local_id="client-1",
        payload={
            "name": "Ali", "phone": "+998901112233",
            "opening_balances": {"UZS": "150000", "USD": "12.50"},
        },
    )
    client = await session.scalar(select(Client).where(Client.store_id == store.id))
    assert client is not None and client.legacy_id == "client-1"
    balances = (await session.scalars(
        select(ClientOpeningBalance).where(ClientOpeningBalance.client_id == client.id)
    )).all()
    assert {row.currency: row.amount for row in balances} == {
        "UZS": Decimal("150000.00"), "USD": Decimal("12.50"),
    }

    await _project(
        session, store, user, entity_type="transaction", local_id="tx-1",
        payload={
            "client_local_id": "client-1", "kind": "debt", "amount": "50000",
            "currency": "UZS", "date": "2026-12-21T10:00:00Z",
            "person_name": "Ali at transaction time",
        },
    )
    transaction = await session.scalar(select(FinancialTransaction).where(FinancialTransaction.store_id == store.id))
    assert transaction.person_name_snapshot == "Ali at transaction time"
    assert transaction.idempotency_key == "sync:transaction:tx-1"

    await _project(
        session, store, user, entity_type="product", local_id="product-1",
        payload={
            "name": "Daftar", "currency": "UZS", "quantity": "3",
            "sale_price": "12000", "cost_price": "9000",
        },
    )
    await _project(
        session, store, user, entity_type="cash_entry", local_id="cash-1",
        payload={
            "amount": "10000", "currency": "UZS", "direction": "in",
            "category": "Savdo",
        },
    )
    await _project(
        session, store, user, entity_type="employee", local_id="employee-1",
        payload={"name": "Vali", "role": "seller"},
    )

    assert await session.scalar(select(func.count()).select_from(FinancialTransaction)) == 1
    assert await session.scalar(select(func.count()).select_from(Product)) == 1
    assert await session.scalar(select(func.count()).select_from(CashEntry)) == 1
    assert await session.scalar(select(func.count()).select_from(Employee)) == 1
    assert await session.scalar(select(func.count()).select_from(AuditLog)) == 5


@pytest.mark.asyncio
async def test_transaction_status_update_is_versioned_without_duplicate_ledger_row(db_session):
    session, store, user = db_session
    await _project(
        session, store, user, entity_type="client", local_id="status-client",
        payload={"name": "Status Client"},
    )
    original = {
        "client_local_id": "status-client",
        "kind": "debt",
        "amount": "125000",
        "currency": "UZS",
        "status": "Faol",
        "person_name": "Status Client",
        "person_phone": "+998901112233",
        "is_supplier": False,
        "sms_enabled": False,
    }
    await _project(
        session, store, user, entity_type="transaction", local_id="status-tx",
        payload=original,
    )
    await session.commit()

    updated = {**original, "status": "O'chirildi"}
    await _project(
        session, store, user, entity_type="transaction", local_id="status-tx",
        payload=updated,
    )
    await session.commit()

    rows = (await session.scalars(
        select(FinancialTransaction).where(FinancialTransaction.store_id == store.id)
    )).all()
    assert len(rows) == 1
    assert rows[0].amount == Decimal("125000.00")
    assert rows[0].kind == "debt"
    assert rows[0].status == "O'chirildi"


@pytest.mark.asyncio
async def test_transaction_cannot_resolve_client_from_another_store(db_session):
    session, store_a, user = db_session
    store_b = Store(name="Other Store", currency="UZS")
    session.add(store_b)
    await session.flush()
    await _project(
        session, store_a, user, entity_type="client", local_id="same-local-id",
        payload={"name": "Tenant A Client"},
    )
    with pytest.raises(ValueError, match="not available"):
        await _project(
            session, store_b, user, entity_type="transaction", local_id="tx-cross-tenant",
            payload={
                "client_local_id": "same-local-id", "kind": "payment",
                "amount": "100", "currency": "UZS",
            },
        )
    assert await session.scalar(
        select(func.count()).select_from(FinancialTransaction)
    ) == 0


@pytest.mark.asyncio
async def test_opening_balance_is_immutable_and_cash_entries_are_append_only(db_session):
    session, store, user = db_session
    await _project(
        session, store, user, entity_type="client", local_id="client-2",
        payload={"name": "Hasan", "opening_balances": {"UZS": "1000"}},
    )
    with pytest.raises(ValueError, match="immutable"):
        await _project(
            session, store, user, entity_type="client", local_id="client-2",
            payload={"name": "Hasan Updated", "opening_balances": {"UZS": "2000"}},
        )
    await _project(
        session, store, user, entity_type="cash_entry", local_id="cash-2",
        payload={"amount": "500", "currency": "UZS", "direction": "out", "category": "Xarajat"},
    )
    with pytest.raises(ValueError, match="append-only"):
        await _project(
            session, store, user, entity_type="cash_entry", local_id="cash-2",
            payload={"amount": "700", "currency": "UZS", "direction": "out", "category": "Xarajat"},
        )


@pytest.mark.asyncio
async def test_client_delete_archives_without_removing_financial_history(db_session):
    session, store, user = db_session
    await _project(
        session, store, user, entity_type="client", local_id="client-3",
        payload={"name": "Archived Client"},
    )
    client = await session.scalar(select(Client).where(Client.store_id == store.id))
    await _project(
        session, store, user, entity_type="client", local_id="client-3",
        payload={}, action="delete",
    )
    await session.refresh(client)
    assert client.is_active is False
    assert await session.scalar(select(func.count()).select_from(Client)) == 1


@pytest.mark.asyncio
async def test_domain_projection_and_sync_receipt_rollback_together(db_session):
    session, store, user = db_session
    operation_id = uuid4()
    with pytest.raises(RuntimeError, match="simulate later sync write failure"):
        async with session.begin():
            await project_sync_operation(
                session,
                store_id=store.id,
                actor_user_id=user.id,
                operation_id=operation_id,
                entity_type="client",
                local_id="atomic-client",
                action="upsert",
                payload={"name": "Atomic Client"},
            )
            session.add(SyncRecord(
                store_id=store.id, entity_type="client", local_id="atomic-client",
                payload={"name": "Atomic Client"}, version=1, is_deleted=False,
            ))
            session.add(SyncChange(
                store_id=store.id, entity_type="client", local_id="atomic-client",
                version=1, payload={"name": "Atomic Client"}, is_deleted=False,
            ))
            session.add(SyncOperation(
                store_id=store.id, operation_id=operation_id,
                request_hash="a" * 64, result={"operation_id": str(operation_id)},
            ))
            await session.flush()
            raise RuntimeError("simulate later sync write failure")

    assert await session.scalar(select(func.count()).select_from(Client)) == 0
    assert await session.scalar(select(func.count()).select_from(AuditLog)) == 0
    assert await session.scalar(select(func.count()).select_from(SyncRecord)) == 0
    assert await session.scalar(select(func.count()).select_from(SyncChange)) == 0
    assert await session.scalar(select(func.count()).select_from(SyncOperation)) == 0



@pytest.mark.asyncio
async def test_client_with_financial_history_cannot_be_archived(db_session):
    session, store, user = db_session
    await _project(
        session, store, user, entity_type="client", local_id="client-history",
        payload={"name": "History Client"},
    )
    await _project(
        session, store, user, entity_type="transaction", local_id="history-tx",
        payload={
            "client_local_id": "client-history", "kind": "debt",
            "amount": "1000", "currency": "UZS",
        },
    )
    with pytest.raises(ValueError, match="financial history"):
        await _project(
            session, store, user, entity_type="client", local_id="client-history",
            payload={}, action="delete",
        )
    client = await session.scalar(select(Client).where(Client.legacy_id == "client-history"))
    assert client.is_active is True



@pytest.mark.asyncio
async def test_new_operation_id_cannot_duplicate_transaction_local_identity(db_session):
    session, store, user = db_session
    await _project(
        session, store, user, entity_type="client", local_id="client-duplicate",
        payload={"name": "Duplicate Guard"},
    )
    await _project(
        session, store, user, entity_type="transaction", local_id="same-tx-id",
        payload={
            "client_local_id": "client-duplicate", "kind": "payment",
            "amount": "250", "currency": "UZS",
        },
    )
    await session.commit()

    with pytest.raises(ValueError, match="Transaction status is required"):
        await _project(
            session, store, user, entity_type="transaction", local_id="same-tx-id",
            payload={
                "client_local_id": "client-duplicate", "kind": "payment",
                "amount": "250", "currency": "UZS",
            },
        )
    await session.rollback()
    assert await session.scalar(
        select(func.count()).select_from(FinancialTransaction)
    ) == 1



@pytest.mark.asyncio
async def test_push_replay_changed_payload_and_stale_version_are_safe(db_session):
    session, store, user = db_session
    device_id = uuid4()
    session.add(SyncDevice(
        store_id=store.id, device_id=device_id, user_id=user.id,
        app_version="25.0", device_name="CI test device",
    ))
    await session.commit()
    ctx = TenantContext(
        user_id=user.id, store_id=store.id, role="owner", permissions="{}",
    )
    operation_id = uuid4()
    operation = SyncOperationInput(
        operation_id=operation_id, entity_type="client", local_id="route-client",
        action="upsert", expected_version=0, payload={"name": "Route Client"},
    )
    request = PushRequest(device_id=device_id, operations=[operation])

    first = await push_changes(request, ctx, session)
    assert first.results[0].status == "accepted"
    assert first.results[0].version == 1

    replay = await push_changes(request, ctx, session)
    assert replay.results[0].status == "already_applied"

    changed = SyncOperationInput(
        operation_id=operation_id, entity_type="client", local_id="route-client",
        action="upsert", expected_version=0, payload={"name": "Changed Payload"},
    )
    changed_result = await push_changes(
        PushRequest(device_id=device_id, operations=[changed]), ctx, session,
    )
    assert changed_result.results[0].status == "conflict"

    stale = SyncOperationInput(
        operation_id=uuid4(), entity_type="client", local_id="route-client",
        action="upsert", expected_version=0, payload={"name": "Stale Update"},
    )
    stale_result = await push_changes(
        PushRequest(device_id=device_id, operations=[stale]), ctx, session,
    )
    assert stale_result.results[0].status == "conflict"
    assert await session.scalar(select(func.count()).select_from(Client)) == 1
    assert await session.scalar(select(func.count()).select_from(SyncOperation)) == 1


@pytest.mark.asyncio
async def test_push_accepts_versioned_transaction_status_update(db_session):
    session, store, user = db_session
    device_id = uuid4()
    session.add(SyncDevice(
        store_id=store.id, device_id=device_id, user_id=user.id,
        app_version="25.0", device_name="Owner device",
    ))
    await session.commit()
    ctx = TenantContext(
        user_id=user.id, store_id=store.id, role="owner", permissions="{}",
    )

    client_op = SyncOperationInput(
        operation_id=uuid4(), entity_type="client", local_id="status-route-client",
        action="upsert", expected_version=0, payload={"name": "Status Route Client"},
    )
    client_result = await push_changes(
        PushRequest(device_id=device_id, operations=[client_op]), ctx, session,
    )
    assert client_result.results[0].status == "accepted"

    transaction_payload = {
        "client_local_id": "status-route-client",
        "kind": "debt",
        "amount": "50000",
        "currency": "UZS",
        "status": "Faol",
        "person_name": "Status Route Client",
        "is_supplier": False,
        "sms_enabled": False,
    }
    first_tx = SyncOperationInput(
        operation_id=uuid4(), entity_type="transaction", local_id="status-route-tx",
        action="upsert", expected_version=0, payload=transaction_payload,
    )
    first_result = await push_changes(
        PushRequest(device_id=device_id, operations=[first_tx]), ctx, session,
    )
    assert first_result.results[0].status == "accepted"
    assert first_result.results[0].version == 1

    status_tx = SyncOperationInput(
        operation_id=uuid4(), entity_type="transaction", local_id="status-route-tx",
        action="upsert", expected_version=1,
        payload={**transaction_payload, "status": "O'chirildi"},
    )
    status_result = await push_changes(
        PushRequest(device_id=device_id, operations=[status_tx]), ctx, session,
    )
    assert status_result.results[0].status == "accepted"
    assert status_result.results[0].version == 2
    assert await session.scalar(
        select(func.count()).select_from(FinancialTransaction)
    ) == 1
    transaction = await session.scalar(select(FinancialTransaction).where(
        FinancialTransaction.legacy_tx_id == hashlib.sha256(
            f"{device_id}:status-route-tx".encode("utf-8")
        ).hexdigest()
    ))
    assert transaction.status == "O'chirildi"


@pytest.mark.asyncio
async def test_cashier_cannot_push_debt_transaction(db_session):
    session, store, user = db_session
    device_id = uuid4()
    session.add(SyncDevice(
        store_id=store.id, device_id=device_id, user_id=user.id,
        app_version="25.0", device_name="Cashier device",
    ))
    await session.commit()
    ctx = TenantContext(
        user_id=user.id, store_id=store.id, role="cashier", permissions="{}",
    )
    operation = SyncOperationInput(
        operation_id=uuid4(), entity_type="transaction", local_id="cashier-debt",
        action="upsert", expected_version=0,
        payload={
            "client_local_id": "missing-client", "kind": "debt",
            "amount": "1000", "currency": "UZS",
        },
    )
    response = await push_changes(
        PushRequest(device_id=device_id, operations=[operation]), ctx, session,
    )
    assert response.results[0].status == "rejected"
    assert await session.scalar(
        select(func.count()).select_from(FinancialTransaction)
    ) == 0



@pytest.mark.asyncio
async def test_revoked_device_cannot_push_or_pull(db_session):
    session, store, user = db_session
    device_id = uuid4()
    session.add(SyncDevice(
        store_id=store.id, device_id=device_id, user_id=user.id,
        app_version="25.0", device_name="Revoked device", is_revoked=True,
    ))
    await session.commit()
    ctx = TenantContext(
        user_id=user.id, store_id=store.id, role="owner", permissions="{}",
    )
    operation = SyncOperationInput(
        operation_id=uuid4(), entity_type="client", local_id="revoked-client",
        action="upsert", expected_version=0, payload={"name": "Must not sync"},
    )
    with pytest.raises(HTTPException) as push_error:
        await push_changes(
            PushRequest(device_id=device_id, operations=[operation]), ctx, session,
        )
    assert push_error.value.status_code == 403

    with pytest.raises(HTTPException) as pull_error:
        await pull_changes(device_id=device_id, cursor="", limit=100, ctx=ctx, db=session)
    assert pull_error.value.status_code == 403
    assert await session.scalar(select(func.count()).select_from(Client)) == 0


@pytest.mark.asyncio
async def test_device_registered_to_another_user_cannot_sync(db_session):
    session, store, user = db_session
    other_user = User(
        phone=f"+997{uuid4().int % 10**9:09d}",
        full_name="Different User",
        password_hash="test-hash",
    )
    session.add(other_user)
    await session.flush()
    device_id = uuid4()
    session.add(SyncDevice(
        store_id=store.id, device_id=device_id, user_id=other_user.id,
        app_version="25.0", device_name="Another user's device",
    ))
    await session.commit()
    ctx = TenantContext(
        user_id=user.id, store_id=store.id, role="owner", permissions="{}",
    )

    with pytest.raises(HTTPException) as push_error:
        await push_changes(
            PushRequest(device_id=device_id, operations=[
                SyncOperationInput(
                    operation_id=uuid4(), entity_type="client", local_id="foreign-client",
                    action="upsert", expected_version=0, payload={"name": "Foreign"},
                ),
            ]),
            ctx, session,
        )
    assert push_error.value.status_code == 403

    with pytest.raises(HTTPException) as pull_error:
        await pull_changes(device_id=device_id, cursor="", limit=100, ctx=ctx, db=session)
    assert pull_error.value.status_code == 403


@pytest.mark.asyncio
async def test_same_local_ids_from_two_devices_do_not_collide(db_session):
    session, store, user = db_session
    device_a, device_b = uuid4(), uuid4()
    for device_id, phone, person, amount in (
        (device_a, "+998901111111", "Cashier A customer", "1000"),
        (device_b, "+998902222222", "Cashier B customer", "2000"),
    ):
        await _project(
            session, store, user, device_id=device_id,
            entity_type="client", local_id="1",
            payload={"name": person, "phone": phone, "sms_enabled": False},
        )
        await _project(
            session, store, user, device_id=device_id,
            entity_type="transaction", local_id="1",
            payload={
                "client_local_id": "1", "kind": "debt", "amount": amount,
                "currency": "UZS", "status": "Faol", "sms_enabled": False,
            },
        )
    await session.commit()
    clients = (await session.scalars(select(Client).where(Client.store_id == store.id))).all()
    transactions = (await session.scalars(select(FinancialTransaction).where(FinancialTransaction.store_id == store.id))).all()
    aliases = (await session.scalars(select(SyncEntityIdentity).where(SyncEntityIdentity.store_id == store.id))).all()
    assert len(clients) == 2
    assert len(transactions) == 2
    assert len({row.legacy_tx_id for row in transactions}) == 2
    assert all(len(row.legacy_tx_id) == 64 for row in transactions)
    assert len(aliases) == 4
    assert {row.device_id for row in aliases} == {device_a, device_b}


@pytest.mark.asyncio
async def test_two_devices_can_alias_the_same_customer_without_replacing_identity(db_session):
    session, store, user = db_session
    device_a, device_b = uuid4(), uuid4()
    await _project(session, store, user, device_id=device_a, entity_type="client", local_id="1",
                   payload={"name": "Existing Customer", "phone": "+998909991122"})
    await _project(session, store, user, device_id=device_b, entity_type="client", local_id="77",
                   payload={"name": "Existing Customer renamed", "phone": "+998909991122"})
    await _project(session, store, user, device_id=device_b, entity_type="transaction", local_id="77",
                   payload={"client_local_id": "77", "kind": "debt", "amount": "35000",
                            "currency": "UZS", "status": "Faol", "sms_enabled": False})
    await session.commit()
    clients = (await session.scalars(select(Client).where(Client.store_id == store.id))).all()
    aliases = (await session.scalars(select(SyncEntityIdentity).where(
        SyncEntityIdentity.store_id == store.id, SyncEntityIdentity.entity_type == "client"
    ))).all()
    transaction = await session.scalar(select(FinancialTransaction).where(FinancialTransaction.store_id == store.id))
    assert len(clients) == 1
    assert len(aliases) == 2
    assert aliases[0].domain_entity_id == aliases[1].domain_entity_id == str(clients[0].id)
    assert transaction.client_id == clients[0].id

@pytest.mark.asyncio
async def test_second_device_updates_pulled_customer_and_creates_transaction(db_session):
    session, store, user = db_session
    device_a, device_b = uuid4(), uuid4()
    for device_id, name in ((device_a, "Owner phone"), (device_b, "Second phone")):
        session.add(SyncDevice(
            store_id=store.id, device_id=device_id, user_id=user.id,
            app_version="25.0", device_name=name,
        ))
    await session.commit()
    ctx = TenantContext(user_id=user.id, store_id=store.id, role="owner", permissions="{}")
    shared_client_key = str(uuid4())

    first_client = SyncOperationInput(
        operation_id=uuid4(), entity_type="client", local_id=shared_client_key,
        action="upsert", expected_version=0,
        payload={"name": "Ali", "phone": "+998901112233", "is_supplier": False,
                 "opening_balances": {"UZS": "0", "USD": "0"}},
    )
    first = await push_changes(PushRequest(device_id=device_a, operations=[first_client]), ctx, session)
    assert first.results[0].status == "accepted"
    assert first.results[0].version == 1

    # The second phone has pulled this customer's sync_key/version. It has no
    # device-B SyncRecord yet, so the server must resolve the shared alias and
    # apply the update to the existing domain customer instead of rejecting v1.
    second_client = SyncOperationInput(
        operation_id=uuid4(), entity_type="client", local_id=shared_client_key,
        action="upsert", expected_version=1,
        payload={"name": "Ali Updated", "phone": "+998901112233", "is_supplier": False,
                 "opening_balances": {"UZS": "0", "USD": "0"}},
    )
    second = await push_changes(PushRequest(device_id=device_b, operations=[second_client]), ctx, session)
    assert second.results[0].status == "accepted"
    assert second.results[0].version == 2

    second_transaction = SyncOperationInput(
        operation_id=uuid4(), entity_type="transaction", local_id=str(uuid4()),
        action="upsert", expected_version=0,
        payload={"client_local_id": shared_client_key, "kind": "debt", "amount": "45000",
                 "currency": "UZS", "status": "Faol", "person_name": "Ali Updated",
                 "person_phone": "+998901112233", "is_supplier": False, "sms_enabled": False},
    )
    transaction_result = await push_changes(
        PushRequest(device_id=device_b, operations=[second_transaction]), ctx, session,
    )
    assert transaction_result.results[0].status == "accepted"

    clients = (await session.scalars(select(Client).where(Client.store_id == store.id))).all()
    transaction = await session.scalar(select(FinancialTransaction).where(
        FinancialTransaction.store_id == store.id
    ))
    assert len(clients) == 1
    assert clients[0].name == "Ali Updated"
    assert transaction is not None and transaction.client_id == clients[0].id


@pytest.mark.asyncio
async def test_push_and_pull_keep_same_local_ids_scoped_to_each_device(db_session):
    session, store, user = db_session
    device_a, device_b = uuid4(), uuid4()
    for device_id in (device_a, device_b):
        session.add(SyncDevice(
            store_id=store.id, device_id=device_id, user_id=user.id,
            app_version="25.0", device_name="Parallel device",
        ))
    await session.commit()
    ctx = TenantContext(
        user_id=user.id, store_id=store.id, role="owner", permissions="{}",
    )

    for device_id, phone, person, amount in (
        (device_a, "+998901010101", "Phone A", "11000"),
        (device_b, "+998902020202", "Phone B", "22000"),
    ):
        client = SyncOperationInput(
            operation_id=uuid4(), entity_type="client", local_id="1",
            action="upsert", expected_version=0,
            payload={"name": person, "phone": phone, "is_supplier": False},
        )
        client_result = await push_changes(
            PushRequest(device_id=device_id, operations=[client]), ctx, session,
        )
        assert client_result.results[0].status == "accepted"

        transaction = SyncOperationInput(
            operation_id=uuid4(), entity_type="transaction", local_id="1",
            action="upsert", expected_version=0,
            payload={
                "client_local_id": "1", "kind": "debt", "amount": amount,
                "currency": "UZS", "status": "Faol", "person_name": person,
                "person_phone": phone, "is_supplier": False, "sms_enabled": False,
            },
        )
        transaction_result = await push_changes(
            PushRequest(device_id=device_id, operations=[transaction]), ctx, session,
        )
        assert transaction_result.results[0].status == "accepted"

    records = (await session.scalars(
        select(SyncRecord).where(SyncRecord.store_id == store.id)
    )).all()
    changes = (await session.scalars(
        select(SyncChange).where(SyncChange.store_id == store.id)
    )).all()
    clients = (await session.scalars(
        select(Client).where(Client.store_id == store.id)
    )).all()
    transactions = (await session.scalars(
        select(FinancialTransaction).where(FinancialTransaction.store_id == store.id)
    )).all()
    assert len(records) == 4
    assert {row.device_id for row in records} == {device_a, device_b}
    assert len(changes) == 4
    assert {row.device_id for row in changes} == {device_a, device_b}
    assert len(clients) == 2
    assert len(transactions) == 2
    assert {row.legacy_tx_id for row in transactions} == {
        hashlib.sha256(f"{device_a}:1".encode("utf-8")).hexdigest(),
        hashlib.sha256(f"{device_b}:1".encode("utf-8")).hexdigest(),
    }

    pulled = await pull_changes(
        device_id=device_a, cursor="", limit=100, ctx=ctx, db=session,
    )
    assert len(pulled.changes) == 4
    assert {change.source_device_id for change in pulled.changes} == {device_a, device_b}


@pytest.mark.asyncio
async def test_cashier_does_not_claim_legacy_owner_sync_identity(db_session):
    session, store, user = db_session
    device_id = uuid4()
    session.add(SyncDevice(
        store_id=store.id, device_id=device_id, user_id=user.id,
        app_version="25.0", device_name="Cashier device",
    ))
    legacy_client = Client(store_id=store.id, legacy_id="1", name="Legacy owner customer", phone="+998901234567")
    session.add(legacy_client)
    session.add(SyncRecord(
        store_id=store.id, device_id=None, entity_type="client", local_id="1",
        payload={"name": "Legacy owner customer", "phone": "+998901234567"},
        version=1, is_deleted=False,
    ))
    await session.commit()
    ctx = TenantContext(user_id=user.id, store_id=store.id, role="cashier", permissions="{}")
    operation = SyncOperationInput(
        operation_id=uuid4(), entity_type="client", local_id="1",
        action="upsert", expected_version=0,
        payload={"name": "Different cashier customer", "phone": "+998909876543"},
    )
    response = await push_changes(PushRequest(device_id=device_id, operations=[operation]), ctx, session)
    assert response.results[0].status == "accepted"
    records = (await session.scalars(select(SyncRecord).where(SyncRecord.store_id == store.id))).all()
    assert len(records) == 2
    assert any(row.device_id is None and row.local_id == "1" for row in records)
    assert any(row.device_id == device_id and row.local_id == "1" for row in records)
    clients = (await session.scalars(select(Client).where(Client.store_id == store.id))).all()
    assert len(clients) == 2
    assert legacy_client.name == "Legacy owner customer"

@pytest.mark.asyncio
async def test_cashier_transaction_resolves_customer_from_owner_device_alias_without_phone(db_session):
    session, store, user = db_session
    owner_device, cashier_device = uuid4(), uuid4()
    await _project(
        session, store, user, device_id=owner_device,
        entity_type="client", local_id="owner-client-17",
        payload={"name": "No Phone Customer", "phone": "", "is_supplier": False},
    )
    await _project(
        session, store, user, device_id=cashier_device,
        entity_type="transaction", local_id="cashier-tx-17",
        payload={
            "client_local_id": "cashier-local-client-9",
            "client_source_device_id": str(owner_device),
            "client_source_local_id": "owner-client-17",
            "kind": "debt", "amount": "45000", "currency": "UZS",
            "status": "Faol", "person_name": "No Phone Customer",
            "person_phone": "", "is_supplier": False, "sms_enabled": False,
        },
    )
    await session.commit()

    clients = (await session.scalars(
        select(Client).where(Client.store_id == store.id)
    )).all()
    transaction = await session.scalar(select(FinancialTransaction).where(
        FinancialTransaction.store_id == store.id
    ))
    assert len(clients) == 1
    assert transaction is not None
    assert transaction.client_id == clients[0].id


@pytest.mark.asyncio
async def test_cashier_transaction_resolves_legacy_customer_alias(db_session):
    session, store, user = db_session
    cashier_device = uuid4()
    legacy_client = Client(
        store_id=store.id, legacy_id="legacy-client-5",
        name="Legacy No Phone", phone=None, is_supplier=False,
    )
    session.add(legacy_client)
    await session.flush()
    await _project(
        session, store, user, device_id=cashier_device,
        entity_type="transaction", local_id="cashier-legacy-tx",
        payload={
            "client_local_id": "cashier-local-client-5",
            "client_legacy_local_id": "legacy-client-5",
            "kind": "debt", "amount": "12000", "currency": "UZS",
            "status": "Faol", "person_name": "Legacy No Phone",
            "person_phone": "", "is_supplier": False, "sms_enabled": False,
        },
    )
    await session.commit()

    clients = (await session.scalars(
        select(Client).where(Client.store_id == store.id)
    )).all()
    transaction = await session.scalar(select(FinancialTransaction).where(
        FinancialTransaction.store_id == store.id
    ))
    assert len(clients) == 1
    assert transaction is not None
    assert transaction.client_id == legacy_client.id
