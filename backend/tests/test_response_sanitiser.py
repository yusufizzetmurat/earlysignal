"""No API response may carry advice-shaped fields."""

import json
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.testclient import TestClient

from app.api.middleware.response_sanitiser import (
    BLOCKED_FIELDS,
    ResponseSanitiser,
    strip_blocked,
)

ADVICE_PAYLOAD: dict[str, Any] = {
    "ticker": "AKCAL",
    "risk": "high",
    "risk_p": 0.91,
    "recommendation": "sell",
    "Action": "SELL",
    "signal_type": "bearish",
    "tavsiye": "sat",
    "öneri": "tut",
    "AL": True,
    "nested": {"buy": 1, "keep": {"hold": 2, "ok": 3}},
    "items": [{"sell": 1, "label": "negative"}, {"tut": 0, "x": [{"sat": 1, "y": 2}]}],
}


def assert_no_blocked_keys(value: Any) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            assert key.casefold() not in BLOCKED_FIELDS, f"blocked key leaked: {key}"
            assert_no_blocked_keys(child)
    elif isinstance(value, list):
        for child in value:
            assert_no_blocked_keys(child)


def test_blocklist() -> None:
    assert {
        "recommendation", "action", "buy", "sell", "hold", "signal_type",
        "tavsiye", "al", "sat", "tut", "öneri",
    } == BLOCKED_FIELDS  # fmt: skip


def test_strip_blocked_is_recursive_and_case_insensitive() -> None:
    cleaned = strip_blocked(ADVICE_PAYLOAD)
    assert_no_blocked_keys(cleaned)
    assert cleaned["risk"] == "high"
    assert cleaned["nested"] == {"keep": {"ok": 3}}
    assert cleaned["items"] == [{"label": "negative"}, {"x": [{"y": 2}]}]


def test_strip_blocked_leaves_values_alone() -> None:
    # values are data (e.g. a disclosure sentence containing "sat"); only keys are policed
    assert strip_blocked({"text": "hisse sat"}) == {"text": "hisse sat"}


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.add_middleware(ResponseSanitiser)

    @app.get("/json")
    def json_route() -> dict[str, Any]:
        return ADVICE_PAYLOAD

    @app.get("/problem")
    def problem_route() -> JSONResponse:
        return JSONResponse(
            {"title": "x", "action": "retry"},
            status_code=400,
            media_type="application/problem+json",
        )

    @app.get("/text")
    def text_route() -> PlainTextResponse:
        return PlainTextResponse("buy: 1 (plain text, not JSON)")

    @app.get("/stream")
    def stream_route() -> StreamingResponse:
        chunks = [b'{"risk": "low", ', b'"sell": true}']
        return StreamingResponse(iter(chunks), media_type="application/json")

    return TestClient(app)


def test_json_response_is_sanitised_with_correct_length(client: TestClient) -> None:
    response = client.get("/json")
    assert response.status_code == 200
    body = response.json()
    assert_no_blocked_keys(body)
    assert body["risk_p"] == 0.91
    assert int(response.headers["content-length"]) == len(response.content)


def test_problem_json_is_sanitised(client: TestClient) -> None:
    response = client.get("/problem")
    assert response.status_code == 400
    assert response.json() == {"title": "x"}


def test_streamed_json_is_sanitised(client: TestClient) -> None:
    assert client.get("/stream").json() == {"risk": "low"}


def test_non_json_text_passes_through(client: TestClient) -> None:
    assert client.get("/text").text == "buy: 1 (plain text, not JSON)"


def test_brace_prefixed_text_that_is_not_json_passes_through() -> None:
    client = _app(lambda: PlainTextResponse("{not json} just braces"))
    assert client.get("/r").text == "{not json} just braces"


def test_invalid_json_body_is_withheld() -> None:
    app = FastAPI()
    app.add_middleware(ResponseSanitiser)

    @app.get("/broken")
    def broken() -> PlainTextResponse:
        return PlainTextResponse('{"buy": 1', media_type="application/json")

    response = TestClient(app).get("/broken")
    assert response.status_code == 500
    assert "buy" not in response.text
    assert json.loads(response.text)["title"]


@pytest.mark.parametrize("key", ["ÖNERİ", "TAVSİYE", "Tavsi̇ye", "tavsıye", "TUT", "Öneri", "SAT"])
def test_turkish_case_and_diacritic_variants_are_stripped(key: str) -> None:
    assert strip_blocked({key: 1, "risk": "low"}) == {"risk": "low"}


def test_similar_but_allowed_keys_survive() -> None:
    allowed = {"altman": 1, "satir": 2, "holder": 3, "actions_count": 4, "sentiment": 5}
    assert strip_blocked(allowed) == allowed


def test_the_earlier_name_fields_are_not_blocked() -> None:
    """The company page's earlier names and the search's reason must survive."""
    page = {
        "ticker": "ALTNX",
        "earlier_names": [
            {"kind": "code", "value": "ALTNY", "until": "2025-11-13"},
            {"kind": "title", "value": "KOZA ALTIN İŞLETMELERİ A.Ş.", "until": "2025-11-06"},
        ],
    }
    hit = {"ticker": "ALTNX", "matched_on": {"kind": "code", "value": "ALTNY", "until": None}}
    assert strip_blocked(page) == page
    assert strip_blocked(hit) == hit
    assert_no_blocked_keys(page)
    assert_no_blocked_keys(hit)


def _app(route: Any, path: str = "/r") -> TestClient:
    app = FastAPI()
    app.add_middleware(ResponseSanitiser)
    app.get(path)(route)
    return TestClient(app)


def test_json_without_content_type_is_still_sanitised() -> None:
    from fastapi import Response

    client = _app(lambda: Response(content='{"buy": 1, "risk": "low"}'))
    assert json.loads(client.get("/r").content) == {"risk": "low"}


def test_json_sent_as_text_plain_is_sanitised() -> None:
    client = _app(lambda: PlainTextResponse('  [{"sell": 1, "x": 2}]'))
    assert json.loads(client.get("/r").content) == [{"x": 2}]


def test_html_is_not_buffered_or_touched() -> None:
    from fastapi.responses import HTMLResponse

    client = _app(lambda: HTMLResponse('<pre>{"buy": 1}</pre>'))
    assert client.get("/r").text == '<pre>{"buy": 1}</pre>'


def test_empty_json_body_passes_through() -> None:
    from fastapi import Response

    app = FastAPI()
    app.add_middleware(ResponseSanitiser)

    @app.delete("/r", status_code=204)
    def delete() -> None:
        return None

    @app.get("/empty")
    def empty() -> Response:
        return Response(status_code=200, media_type="application/json")

    client = TestClient(app)
    assert client.delete("/r").status_code == 204
    assert client.get("/empty").status_code == 200


def test_non_ascii_values_keep_correct_content_length(client: TestClient) -> None:
    app = FastAPI()
    app.add_middleware(ResponseSanitiser)

    @app.get("/tr")
    def tr() -> dict[str, Any]:
        return {"name": "AKÇALI TASARRUF TASARRUF FİNANSMAN A.Ş.", "sat": 1}

    response = TestClient(app).get("/tr")
    assert response.json() == {"name": "AKÇALI TASARRUF TASARRUF FİNANSMAN A.Ş."}
    assert int(response.headers["content-length"]) == len(response.content)


def test_stripped_keys_are_logged(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("WARNING"):
        client.get("/json")
    assert any(
        "recommendation" in r.getMessage() and "/json" in r.getMessage() for r in caplog.records
    )


def test_withheld_response_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    client = _app(lambda: PlainTextResponse('{"buy": 1', media_type="application/json"))
    with caplog.at_level("ERROR"):
        assert client.get("/r").status_code == 500
    assert any("withheld" in r.getMessage() for r in caplog.records)
