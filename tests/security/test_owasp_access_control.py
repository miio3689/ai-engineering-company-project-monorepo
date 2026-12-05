"""OWASP A01 (Broken Access Control) and A07 (Authentication Failures): reproducible evidence.

Attack reproduced end to end through the real FastAPI app, real sign-up, real login
and real signed JWTs (only the TinyDB files are temporary):

1. A stranger signs up with the public ``POST /users`` (always role ``user``).
2. Before the fix that account could delete a supplier, change its rate, list every
   user's email and register the CEO's decision on an RFP. Now each of those
   answers 403, while managers/admins keep doing their work.
3. Before the fix ``POST /auth/login`` accepted unlimited wrong passwords. Now the
   sixth attempt in a row answers 429 with ``Retry-After``, even with the right password.

Run:  uv run pytest tests/security -v
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

import services.api.tests  # noqa: F401  sets the fake JWT_SECRET_KEY the API needs to import
from services.api import database, seed, services_auth
from services.api.app import main
from services.api.login_throttle import LoginLocked, LoginThrottle, login_throttle
from services.api.models import UserCreate, UserRole

PASSWORD = "owasp-tests-password"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(services_auth, "AUTH_DATABASE_PATH", tmp_path / "auth.json")
    monkeypatch.setattr(database, "DATABASE_PATH", tmp_path / "suppliers.json")
    login_throttle.reset()
    with TestClient(main.app) as test_client:
        yield test_client
    login_throttle.reset()


def sign_up(client: TestClient, email: str) -> int:
    response = client.post("/users", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def login(client: TestClient, email: str, password: str = PASSWORD):
    return client.post("/auth/login", data={"username": email, "password": password})


def bearer(client: TestClient, email: str) -> dict[str, str]:
    response = login(client, email)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def staff(client: TestClient, email: str, role: UserRole) -> dict[str, str]:
    services_auth.crear_usuario(UserCreate(email=email, password=PASSWORD, role=role))
    return bearer(client, email)


def create_supplier(client: TestClient, headers: dict[str, str]) -> int:
    payload = dict(seed.SUPPLIERS_SEED[0], name="Proveedor auditoría OWASP")
    response = client.post("/suppliers", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["id"]


# ------------------------------------------------------------------ A01


def test_self_registered_account_cannot_tamper_with_suppliers(client):
    admin = staff(client, "admin@brasaland.test", UserRole.admin)
    supplier_id = create_supplier(client, admin)

    sign_up(client, "stranger@example.com")
    stranger = bearer(client, "stranger@example.com")

    assert client.delete(f"/suppliers/{supplier_id}", headers=stranger).status_code == 403
    assert client.patch(f"/suppliers/{supplier_id}/rate", json={"rate_per_unit": 0.01}, headers=stranger).status_code == 403
    assert client.patch(f"/suppliers/{supplier_id}/status", json={"status": "suspended"}, headers=stranger).status_code == 403
    assert client.post("/suppliers", json=dict(seed.SUPPLIERS_SEED[0]), headers=stranger).status_code == 403

    # Nothing changed, and reading is still allowed.
    record = client.get(f"/suppliers/{supplier_id}", headers=stranger)
    assert record.status_code == 200
    assert record.json()["rate_per_unit"] == seed.SUPPLIERS_SEED[0]["rate_per_unit"]
    assert record.json()["status"] == seed.SUPPLIERS_SEED[0]["status"]


def test_manager_runs_operations_but_only_admin_deletes(client):
    admin = staff(client, "admin@brasaland.test", UserRole.admin)
    manager = staff(client, "manager@brasaland.test", UserRole.manager)
    supplier_id = create_supplier(client, manager)

    assert client.patch(f"/suppliers/{supplier_id}/rate", json={"rate_per_unit": 9.5}, headers=manager).status_code == 200
    assert client.delete(f"/suppliers/{supplier_id}", headers=manager).status_code == 403
    assert client.delete(f"/suppliers/{supplier_id}", params={"confirm": "true"}, headers=admin).status_code == 204


def test_user_directory_is_admin_only_and_users_only_read_themselves(client):
    admin = staff(client, "admin@brasaland.test", UserRole.admin)
    victim_id = sign_up(client, "victim@example.com")
    stranger_id = sign_up(client, "stranger@example.com")
    stranger = bearer(client, "stranger@example.com")

    assert client.get("/users", headers=stranger).status_code == 403
    assert client.get(f"/users/{victim_id}", headers=stranger).status_code == 403
    assert client.get(f"/users/{stranger_id}", headers=stranger).json()["email"] == "stranger@example.com"

    directory = client.get("/users", headers=admin)
    assert directory.status_code == 200
    assert {"victim@example.com", "stranger@example.com"} <= {user["email"] for user in directory.json()}


def test_privilege_escalation_through_profile_update_is_still_blocked(client):
    stranger_id = sign_up(client, "stranger@example.com")
    stranger = bearer(client, "stranger@example.com")

    response = client.put(f"/users/{stranger_id}", json={"role": "admin"}, headers=stranger)
    assert response.status_code == 403
    assert client.get("/users", headers=stranger).status_code == 403


def test_ceo_decision_and_department_approvals_need_a_role(client, monkeypatch):
    sign_up(client, "stranger@example.com")
    stranger = bearer(client, "stranger@example.com")
    manager = staff(client, "manager@brasaland.test", UserRole.manager)
    body = {"decision": "aprobar", "approver": "Mariana Restrepo"}
    url = "/rfp/tickets/RFP-2026-0001/approvals/{department}"

    # The role check runs before any database or queue access.
    assert client.post(url.format(department="operaciones"), json=body, headers=stranger).status_code == 403
    assert client.post(url.format(department="ceo"), json=body, headers=stranger).status_code == 403
    assert client.post(url.format(department="ceo"), json=body, headers=manager).status_code == 403


def test_inventory_and_pipeline_writes_need_manager(client):
    sign_up(client, "stranger@example.com")
    stranger = bearer(client, "stranger@example.com")

    assert client.post("/inventory/products", json={}, headers=stranger).status_code == 403
    assert client.post("/inventory/orders/inbound", json={}, headers=stranger).status_code == 403
    assert client.post("/inventory/orders/outbound", json={}, headers=stranger).status_code == 403
    assert client.post("/reporting/pipeline-runs", json={}, headers=stranger).status_code == 403


# ------------------------------------------------------------------ A07


def test_login_locks_after_five_wrong_passwords(client):
    sign_up(client, "victim@example.com")

    for _ in range(5):
        assert login(client, "victim@example.com", "wrong-password").status_code == 401

    locked = login(client, "victim@example.com")  # even the RIGHT password
    assert locked.status_code == 429
    assert int(locked.headers["Retry-After"]) > 0
    assert "access_token" not in locked.json()

    # Other accounts are not affected, and the email is matched case-insensitively.
    sign_up(client, "other@example.com")
    assert login(client, "other@example.com").status_code == 200
    assert login(client, "  VICTIM@example.com ", "wrong-password").status_code == 429


def test_successful_login_resets_the_failure_counter(client):
    sign_up(client, "camila@example.com")
    for _ in range(4):
        assert login(client, "camila@example.com", "typo").status_code == 401
    assert login(client, "camila@example.com").status_code == 200
    for _ in range(4):
        assert login(client, "camila@example.com", "typo").status_code == 401
    assert login(client, "camila@example.com").status_code == 200


def test_lock_expires_after_the_lock_window():
    now = [datetime(2026, 12, 3, tzinfo=timezone.utc).timestamp()]
    throttle = LoginThrottle(max_failures=3, window_seconds=60, lock_seconds=300, clock=lambda: now[0])
    for _ in range(3):
        throttle.failure("victim@example.com")
    with pytest.raises(LoginLocked) as locked:
        throttle.check("victim@example.com")
    assert locked.value.retry_after == 300

    now[0] += 299
    with pytest.raises(LoginLocked):
        throttle.check("victim@example.com")
    now[0] += 1
    throttle.check("victim@example.com")  # unlocked


def test_old_failures_outside_the_window_do_not_count():
    now = [0.0]
    throttle = LoginThrottle(max_failures=3, window_seconds=60, lock_seconds=300, clock=lambda: now[0])
    throttle.failure("a@example.com")
    throttle.failure("a@example.com")
    now[0] += 61
    throttle.failure("a@example.com")
    throttle.check("a@example.com")  # only one failure inside the window
