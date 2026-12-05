"""Reproduce the A01 + A07 attack against the API in-process (temporary data, nothing real touched).

Usage, from the root of a checkout (before and after the fix):

    PYTHONPATH=. uv run python docs/security/owasp-top10/repro_access_control.py

It signs up a stranger with the public POST /users, logs in with a real JWT and tries
what an internal role should be needed for, then tries 6 wrong passwords in a row.
Only status codes and counts are printed: no emails, hashes or tokens.
"""

from __future__ import annotations

import logging
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("JWT_SECRET_KEY", "repro-only-jwt-key-with-at-least-32-characters")
sys.path.insert(0, os.getcwd())
logging.disable(logging.CRITICAL)

from fastapi.testclient import TestClient  # noqa: E402

from services.api import database, seed, services_auth  # noqa: E402
from services.api.app import main  # noqa: E402
from services.api.models import UserCreate, UserRole  # noqa: E402

PASSWORD = "repro-password-123"


def run() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="owasp-repro-"))
    services_auth.AUTH_DATABASE_PATH = tmp / "auth.json"
    database.DATABASE_PATH = tmp / "suppliers.json"
    client = TestClient(main.app)

    services_auth.crear_usuario(UserCreate(email="admin@brasaland.test", password=PASSWORD, role=UserRole.admin))
    admin_token = client.post("/auth/login", data={"username": "admin@brasaland.test", "password": PASSWORD}).json()["access_token"]
    admin = {"Authorization": f"Bearer {admin_token}"}
    supplier_id = client.post("/suppliers", json=dict(seed.SUPPLIERS_SEED[0]), headers=admin).json()["id"]

    print("A01 · cuenta creada por un desconocido con POST /users")
    print(f"  POST   /users                      -> {client.post('/users', json={'email': 'stranger@example.com', 'password': PASSWORD}).status_code}")
    token = client.post("/auth/login", data={"username": "stranger@example.com", "password": PASSWORD}).json()["access_token"]
    stranger = {"Authorization": f"Bearer {token}"}
    users = client.get("/users", headers=stranger)
    print(f"  GET    /users (directorio)         -> {users.status_code}"
          + (f"  ({len(users.json())} cuentas expuestas)" if users.status_code == 200 else ""))
    print(f"  PATCH  /suppliers/{supplier_id}/rate          -> {client.patch(f'/suppliers/{supplier_id}/rate', json={'rate_per_unit': 0.01}, headers=stranger).status_code}")
    print(f"  POST   /rfp/.../approvals/ceo       -> {client.post('/rfp/tickets/TCK-000000000000/approvals/ceo', json={'decision': 'aprobar', 'approver': 'x'}, headers=stranger).status_code}")
    print(f"  DELETE /suppliers/{supplier_id}               -> {client.delete(f'/suppliers/{supplier_id}', headers=stranger).status_code}")

    print("A07 · 6 contraseñas incorrectas seguidas y después la correcta")
    codes = [client.post("/auth/login", data={"username": "stranger@example.com", "password": f"guess-{i}"}).status_code for i in range(6)]
    print(f"  intentos fallidos                  -> {codes}")
    final = client.post("/auth/login", data={"username": "stranger@example.com", "password": PASSWORD})
    print(f"  contraseña correcta                -> {final.status_code}"
          + (f" Retry-After={final.headers.get('Retry-After')}" if final.status_code == 429 else ""))


if __name__ == "__main__":
    run()
