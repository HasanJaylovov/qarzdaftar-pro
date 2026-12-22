"""Private service-to-service API for the existing QarzFy Flask Developer Admin.

Register this blueprint from flask_app.py only after applying the additive
external_ref database migration and taking a verified SQLite backup.
"""
import hmac
import re
import secrets
import sqlite3
import time
from datetime import datetime
from flask import Blueprint, jsonify, request


def create_internal_api(db_path: str, service_token: str) -> Blueprint:
    if not service_token or len(service_token) < 32:
        raise RuntimeError("QARZFY_INTERNAL_API_TOKEN is missing or too short")

    api = Blueprint("qarzfy_internal_api", __name__, url_prefix="/internal/v1")

    def authorized() -> bool:
        supplied = request.headers.get("Authorization", "")
        expected = f"Bearer {service_token}"
        return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))

    @api.before_request
    def require_service_auth():
        if not authorized():
            return jsonify({"error": "unauthorized"}), 401

    @api.post("/stores")
    def create_store():
        data = request.get_json(silent=True) or {}
        external_ref = str(data.get("external_ref", "")).strip()
        store_name = str(data.get("store_name", "")).strip()
        phone = str(data.get("phone", "")).strip()
        category = str(data.get("category", "Umumiy")).strip() or "Umumiy"

        # The external reference is the V25 UUID and is the idempotency key.
        try:
            import uuid
            external_ref = str(uuid.UUID(external_ref))
        except (ValueError, TypeError, AttributeError):
            return jsonify({"error": "invalid_external_ref"}), 400

        if not (2 <= len(store_name) <= 160):
            return jsonify({"error": "invalid_store_name"}), 400
        if len(phone) > 24 or not re.fullmatch(r"[+0-9()\- ]*", phone):
            return jsonify({"error": "invalid_phone"}), 400
        if len(category) > 80:
            return jsonify({"error": "invalid_category"}), 400

        conn = sqlite3.connect(db_path, timeout=15)
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT store_id FROM stores WHERE external_ref = ?",
                (external_ref,),
            ).fetchone()
            if existing:
                conn.commit()
                return jsonify({"store_id": existing[0], "created": False})

            store_id = "QD-" + secrets.token_hex(5).upper()
            now_ms = int(time.time() * 1000)
            trial_expiry = now_ms + (10 * 24 * 60 * 60 * 1000)
            created_at = datetime.now().strftime("%Y-%m-%d %H:%M")
            conn.execute(
                """INSERT INTO stores
                   (store_id, store_name, phone, password, category,
                    telegram_channel, active, expiry_millis, created_at, external_ref)
                   VALUES (?, ?, ?, '', ?, '', 1, ?, ?, ?)""",
                (store_id, store_name, phone, category, trial_expiry, created_at, external_ref),
            )
            conn.commit()
            return jsonify({"store_id": store_id, "created": True}), 201
        except sqlite3.IntegrityError:
            conn.rollback()
            # A concurrent retry may have inserted the same external_ref.
            row = conn.execute(
                "SELECT store_id FROM stores WHERE external_ref = ?",
                (external_ref,),
            ).fetchone()
            if row:
                return jsonify({"store_id": row[0], "created": False})
            return jsonify({"error": "store_conflict"}), 409
        except sqlite3.Error:
            conn.rollback()
            return jsonify({"error": "database_error"}), 503
        finally:
            conn.close()

    @api.get("/stores/<store_id>/subscription")
    def get_subscription(store_id: str):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", store_id):
            return jsonify({"error": "invalid_store_id"}), 400
        conn = sqlite3.connect(db_path, timeout=15)
        try:
            row = conn.execute(
                "SELECT active, expiry_millis FROM stores WHERE store_id = ?",
                (store_id,),
            ).fetchone()
        except sqlite3.Error:
            return jsonify({"error": "database_error"}), 503
        finally:
            conn.close()

        if row is None:
            return jsonify({"error": "store_not_found"}), 404

        expiry_millis = int(row[1] or 0)
        active = bool(row[0] == 1 and expiry_millis > int(time.time() * 1000))
        return jsonify({"active": active, "expiry_millis": expiry_millis})

    return api
