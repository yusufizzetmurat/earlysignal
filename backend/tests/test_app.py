from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.main import API_PREFIX, create_app


@pytest.fixture
def app() -> FastAPI:
    app = create_app()

    @app.get("/test/advice")
    def advice() -> dict[str, Any]:
        return {"risk": "high", "recommendation": "sell", "nested": [{"al": True, "ok": 1}]}

    class Body(BaseModel):
        n: int

    @app.post("/test/validate")
    def validate(body: Body) -> dict[str, int]:
        return {"n": body.n}

    @app.get("/test/crash")
    def crash() -> None:
        raise RuntimeError("secret internal detail")

    return app


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


def test_sanitiser_is_installed_on_the_app(client: TestClient) -> None:
    assert client.get("/test/advice").json() == {"risk": "high", "nested": [{"ok": 1}]}


def test_not_found_is_problem_json_with_request_id(client: TestClient) -> None:
    response = client.get("/nope", headers={"x-request-id": "abc123"})
    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["x-request-id"] == "abc123"
    body = response.json()
    assert body["status"] == 404
    assert body["title"] == "Not Found"
    assert body["instance"] == "/nope"
    assert body["request_id"] == "abc123"


def test_request_id_is_minted_when_absent(client: TestClient) -> None:
    assert len(client.get("/test/advice").headers["x-request-id"]) == 32


def test_validation_error_is_problem_json(client: TestClient) -> None:
    response = client.post("/test/validate", json={"n": "x"})
    assert response.status_code == 422
    assert response.json()["title"] == "Validation failed"
    assert response.json()["detail"][0]["loc"] == ["body", "n"]


def test_unhandled_error_hides_internals(client: TestClient) -> None:
    response = client.get(
        "/test/crash", headers={"Origin": "http://localhost:3000", "x-request-id": "req-1"}
    )
    assert response.status_code == 500
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["title"] == "Internal Server Error"
    assert "secret" not in response.text
    # 500s go through the same middleware stack as everything else
    assert response.headers["x-request-id"] == "req-1"
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_unhandled_error_log_carries_request_id(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("ERROR"):
        client.get("/test/crash", headers={"x-request-id": "req-2"})
    assert any("req-2" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("bad", ["x" * 200, "has space", "a/b", ""])
def test_invalid_request_ids_are_replaced(client: TestClient, bad: str) -> None:
    response = client.get("/test/advice", headers={"x-request-id": bad})
    echoed = response.headers["x-request-id"]
    assert echoed != bad
    assert len(echoed) == 32


def test_cors_allows_frontend_origin(client: TestClient) -> None:
    response = client.options(
        f"{API_PREFIX}/health",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"},
    )
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


@pytest.mark.db
async def test_health_checks_database(app: FastAPI, db_session: AsyncSession) -> None:
    async def override() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_db] = override
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.get(f"{API_PREFIX}/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}
