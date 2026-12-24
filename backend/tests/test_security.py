from uuid import uuid4

import jwt
import pytest

from app.security import create_access_token, create_refresh_token, decode_access_token, decode_refresh_token, hash_password, verify_password


def test_password_hash_verifies_without_storing_plaintext():
    hashed = hash_password("correct-horse-battery")
    assert hashed != "correct-horse-battery"
    assert verify_password("correct-horse-battery", hashed)
    assert not verify_password("wrong-password", hashed)


def test_password_minimum_length_is_enforced():
    with pytest.raises(ValueError):
        hash_password("short")


def test_access_token_contains_tenant_claims():
    user_id, store_id = uuid4(), uuid4()
    token = create_access_token(user_id, store_id, "owner")
    claims = decode_access_token(token)
    assert claims["sub"] == str(user_id)
    assert claims["store_id"] == str(store_id)
    assert claims["role"] == "owner"
    assert claims["type"] == "access"


def test_wrong_token_type_is_rejected():
    from app.core.config import settings
    token = jwt.encode({"sub": str(uuid4()), "iss": settings.jwt_issuer, "type": "refresh"}, settings.jwt_secret, algorithm="HS256")
    with pytest.raises(jwt.InvalidTokenError):
        decode_access_token(token)


def test_refresh_token_contains_tenant_claims_and_is_distinct_from_access():
    user_id, store_id = uuid4(), uuid4()
    token = create_refresh_token(user_id, store_id, "owner")
    claims = decode_refresh_token(token)
    assert claims["sub"] == str(user_id)
    assert claims["store_id"] == str(store_id)
    assert claims["role"] == "owner"
    assert claims["type"] == "refresh"
    with pytest.raises(jwt.InvalidTokenError):
        decode_access_token(token)
