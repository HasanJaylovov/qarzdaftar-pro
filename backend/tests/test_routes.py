from app.main import app


def test_core_api_routes_are_registered():
    paths = set(app.openapi()["paths"])
    expected = {
        "/api/v1/auth/register",
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
        "/api/v1/members",
        "/api/v1/clients",
        "/api/v1/transactions/debt",
        "/api/v1/transactions/payment",
        "/api/v1/products",
        "/api/v1/pos/sales",
        "/api/v1/cash/entries",
        "/api/v1/cash/summary",
        "/api/v1/reports/summary",
        "/api/v1/sync/devices",
        "/api/v1/sync/devices/{device_id}/revoke",
        "/api/v1/sync/push",
        "/api/v1/sync/pull",
    }
    assert expected.issubset(paths)
