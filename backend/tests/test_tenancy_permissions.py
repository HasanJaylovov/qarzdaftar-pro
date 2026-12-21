from app.tenancy import TenantContext, has_permission


def _ctx(role: str, permissions: str = "{}") -> TenantContext:
    from uuid import uuid4
    return TenantContext(user_id=uuid4(), store_id=uuid4(), role=role, permissions=permissions)


def test_owner_always_has_permission():
    assert has_permission(_ctx("owner", '{"manage_products": false}'), "manage_products")


def test_manager_default_can_be_explicitly_restricted():
    assert has_permission(_ctx("manager"), "manage_products", default_roles=("manager",))
    assert not has_permission(_ctx("manager", '{"manage_products": false}'), "manage_products", default_roles=("manager",))


def test_employee_requires_explicit_permission():
    assert not has_permission(_ctx("employee"), "add_customer")
    assert has_permission(_ctx("employee", '{"add_customer": true}'), "add_customer")
