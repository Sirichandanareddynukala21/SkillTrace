"""Auth, role checks and health (Phase 0 behaviour)."""
from fastapi.testclient import TestClient

from app.core.security import hash_password
from app.db.models import User
from app.db.session import SessionLocal

PASSWORD = "Demo@123"


def _register(client: TestClient, role: str = "candidate") -> dict[str, str]:
    body = {"name": "Asha", "email": f"{role}@demo.local", "password": PASSWORD, "role": role}
    assert client.post("/api/auth/register", json=body).status_code == 201
    return body


def _token(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_register_login_me(client: TestClient) -> None:
    body = _register(client)
    headers = _token(client, body["email"].upper())  # email is case-insensitive
    me = client.get("/api/auth/me", headers=headers).json()
    assert me["email"] == body["email"] and me["role"] == "candidate"
    assert "password_hash" not in me


def test_bad_credentials_and_input(client: TestClient) -> None:
    body = _register(client)
    wrong = client.post("/api/auth/login", json={"email": body["email"], "password": "nope"})
    assert wrong.status_code == 401 and "Wrong email or password" in wrong.json()["detail"]
    assert client.post("/api/auth/register", json=body).status_code == 409
    short = client.post("/api/auth/register", json={**body, "email": "x@y.z", "password": "abc"})
    assert short.status_code == 422 and "at least 8 characters" in short.json()["detail"]
    assert client.post("/api/auth/register", json={**body, "role": "admin"}).status_code == 422
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer junk"}).status_code == 401


def test_roles(client: TestClient) -> None:
    _register(client, "candidate")
    with SessionLocal() as db:
        db.add(User(name="Admin", email="admin@demo.local", role="admin",
                    password_hash=hash_password(PASSWORD)))
        db.commit()
    assert client.get("/api/admin/users", headers=_token(client, "candidate@demo.local")).status_code == 403
    users = client.get("/api/admin/users", headers=_token(client, "admin@demo.local"))
    assert users.status_code == 200 and len(users.json()) == 2


def test_health(client: TestClient, mock_llm) -> None:  # type: ignore[no-untyped-def]
    import httpx

    mock_llm(lambda request: httpx.Response(200, json={"data": [{"id": "models/gemini-test"}]}))
    body = client.get("/api/health").json()
    assert body["db"]["status"] == "ok" and body["disk"]["status"] in {"ok", "down"}
    assert body["chroma"]["status"] == "ok" and body["embeddings"]["status"] == "ok"
    assert body["llm_gemini"]["status"] == "ok"
    # Ollama answers, but the configured model is not in its list: reported down, with the fix.
    assert body["llm_ollama"]["status"] == "down" and "ollama pull llama-test" in body["llm_ollama"]["detail"]
