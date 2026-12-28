import json
import struct
from datetime import date, datetime

import httpx
import pytest
import respx

from app.config import Settings
from app.services.kap_client import (
    DisclosureDetail,
    KapClient,
    KapError,
    month_windows,
    unwrap_java_bytes,
)

BASE = "https://www.kap.org.tr"
OID = "0a1b2c3d4e5f60718293a4b5c6d7e8f9"


MEMBER = [{"companyCode": "AKCAL", "mkkMemberOid": OID, "title": "AKÇALI TASARRUF FİNANSMAN A.Ş."}]
LISTING = [
    {
        "publishDate": published,
        "kapTitle": "AKÇALI TASARRUF FİNANSMAN A.Ş.",
        "disclosureClass": "ODA",
        "summary": "Yeni İş İlişkisi",
        "subject": "Özel Durum Açıklaması (Genel)",
        "relatedStocks": "",
        "ruleType": "-",
        "disclosureIndex": index,
        "isLate": False,
        "stockCodes": "AKCAL",
    }
    for published, index in (("30.09.2026 11:28:13", 900000003), ("17.09.2026 11:15:24", 900000002))
]
DETAIL = [
    {
        "disclosure": {
            "disclosureBasic": {
                "disclosureId": "0a1b2c",
                "disclosureIndex": 900000001,
                "publishDate": "2025.11.10 11:28:13",
            }
        },
        "disclosureBody": ["<table><tr><td>Örnek</td></tr></table>"],
        "attachments": [{"objId": "abc", "fileName": "rapor.pdf", "fileExtension": "pdf"}],
    }
]


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def client(clock: FakeClock) -> KapClient:
    settings = Settings(min_delay_s=2.0, max_retries=3, backoff_base_s=1.0)
    return KapClient(settings, clock=clock.time, sleep=clock.sleep)


def java_wrap(payload: bytes) -> bytes:
    header = b"\xac\xed\x00\x05ur\x00\x02[B\xac\xf3\x17\xf8\x06\x08T\xe0\x02\x00\x00xp"
    return header + struct.pack(">I", len(payload)) + payload


def test_month_windows_split_on_month_and_year_boundaries() -> None:
    windows = month_windows(date(2025, 11, 15), date(2026, 1, 10))
    assert windows == [
        (date(2025, 11, 15), date(2025, 11, 30)),
        (date(2025, 12, 1), date(2025, 12, 31)),
        (date(2026, 1, 1), date(2026, 1, 10)),
    ]


def test_month_windows_single_day() -> None:
    assert month_windows(date(2026, 2, 3), date(2026, 2, 3)) == [
        (date(2026, 2, 3), date(2026, 2, 3))
    ]


def test_month_windows_rejects_inverted_range() -> None:
    with pytest.raises(ValueError):
        month_windows(date(2026, 2, 3), date(2026, 2, 1))


def test_unwrap_java_bytes_uses_length_prefix() -> None:
    pdf = b"%PDF-1.7\nbody\n%%EOF\n"
    assert unwrap_java_bytes(java_wrap(pdf)) == pdf


def test_unwrap_java_bytes_passes_plain_payload_through() -> None:
    pdf = b"%PDF-1.4\nplain\n%%EOF"
    assert unwrap_java_bytes(pdf) == pdf


def test_unwrap_java_bytes_falls_back_to_pdf_scan_on_bad_length() -> None:
    pdf = b"%PDF-1.7\nx\n%%EOF"
    blob = b"\xac\xed\x00\x05ur\x00\x02[B" + b"\x00" * 13 + b"xp\xff\xff\xff\xff" + pdf
    assert unwrap_java_bytes(blob) == pdf


@respx.mock
def test_resolve_member(client: KapClient) -> None:
    respx.get(f"{BASE}/tr/api/member/filter/AKCAL").respond(json=MEMBER)
    member = client.resolve_member("akcal")
    assert member.mkk_member_oid == OID
    assert member.title.startswith("AKÇALI")


@respx.mock
def test_resolve_member_prefers_the_exact_stock_code(client: KapClient) -> None:
    """The filter matches titles too: "ORNEK" finds every title with that word."""
    rows = [
        {"companyCode": "ORNKA", "mkkMemberOid": "a", "title": "ÖRNEKA TIBBİ MALZEME A.Ş."},
        {
            "companyCode": "ORNEK",
            "mkkMemberOid": "b",
            "title": "ÖRNEK YATIRIM MENKUL DEĞERLER A.Ş.",
        },
        {
            "companyCode": "ORNHO",
            "mkkMemberOid": "c",
            "title": "ÖRNEK YATIRIM TEKNOLOJİ HOLDİNG A.Ş.",
        },
    ]
    respx.get(f"{BASE}/tr/api/member/filter/ORNEK").respond(json=rows)
    assert client.resolve_member("ornek").mkk_member_oid == "b"
    respx.get(f"{BASE}/tr/api/member/filter/ALFAC").respond(
        json=[
            {"companyCode": "ALFAC, ALFAA, ALFAB", "mkkMemberOid": "d", "title": "ALFA BANKASI"},
            {"companyCode": "ALFAY", "mkkMemberOid": "e", "title": "ALFA YATIRIM"},
        ]
    )
    assert client.resolve_member("ALFAC").mkk_member_oid == "d"


@respx.mock
def test_resolve_member_unknown_ticker_raises(client: KapClient) -> None:
    respx.get(f"{BASE}/tr/api/member/filter/NOPE").respond(json=[])
    with pytest.raises(KapError):
        client.resolve_member("NOPE")


@respx.mock
def test_list_disclosures_windows_dedupes_and_sorts(client: KapClient) -> None:
    sample = LISTING
    route = respx.post(f"{BASE}/tr/api/disclosure/members/byCriteria").respond(json=sample)

    items = client.list_disclosures(OID, date(2026, 8, 20), date(2026, 9, 30))

    assert route.call_count == 2  # Aug window + Sep window
    bodies = [json.loads(c.request.content) for c in route.calls]
    assert bodies[0] == {
        "fromDate": "2026-08-20",
        "toDate": "2026-08-31",
        "mkkMemberOidList": [OID],
        "subjectList": [],
    }
    assert bodies[1]["fromDate"] == "2026-09-01"
    assert route.calls[0].request.headers["referer"] == f"{BASE}/tr/bildirim-sorgu"

    # same rows returned for both windows -> deduped
    assert len(items) == len(sample)
    assert [i.publish_date for i in items] == sorted(i.publish_date for i in items)
    first = items[0]
    assert isinstance(first.publish_date, datetime)
    assert first.source_url == f"{BASE}/tr/Bildirim/{first.disclosure_index}"


@respx.mock
def test_get_detail_parses_body_and_attachments(client: KapClient) -> None:
    respx.get(f"{BASE}/tr/api/notification/attachment-detail/900000001").respond(json=DETAIL)
    detail = DisclosureDetail.model_validate(client.get_detail_raw(900000001))
    assert detail.disclosure_index == 900000001
    assert detail.disclosure_id
    assert detail.body_html and "<table" in detail.body_html[0]
    assert len(detail.attachments) == 1
    assert detail.attachments[0].file_name.endswith(".pdf")
    assert detail.publish_date.year == 2025


@respx.mock
def test_download_attachment_unwraps(client: KapClient) -> None:
    pdf = b"%PDF-1.7\nhello\n%%EOF"
    respx.get(f"{BASE}/tr/api/file/download/abc").respond(content=java_wrap(pdf))
    assert client.download_attachment("abc") == pdf


@respx.mock
def test_requests_are_spaced_by_min_delay(client: KapClient, clock: FakeClock) -> None:
    respx.get(f"{BASE}/tr/api/member/filter/AKCAL").respond(json=MEMBER)
    client.resolve_member("AKCAL")
    client.resolve_member("AKCAL")
    client.resolve_member("AKCAL")
    assert clock.sleeps == [2.0, 2.0]


@respx.mock
def test_retries_on_503_honouring_retry_after(client: KapClient, clock: FakeClock) -> None:
    route = respx.get(f"{BASE}/tr/api/member/filter/AKCAL")
    route.side_effect = [
        httpx.Response(503, headers={"Retry-After": "7"}),
        httpx.Response(429),
        httpx.Response(200, json=MEMBER),
    ]
    client.resolve_member("AKCAL")
    assert route.call_count == 3
    assert 7.0 in clock.sleeps
    assert 2.0 in clock.sleeps  # second retry: backoff_base * 2**1


@respx.mock
def test_retries_on_connection_drop(client: KapClient) -> None:
    route = respx.get(f"{BASE}/tr/api/member/filter/AKCAL")
    route.side_effect = [
        httpx.ConnectError("reset"),
        httpx.Response(200, json=MEMBER),
    ]
    client.resolve_member("AKCAL")
    assert route.call_count == 2


@respx.mock
def test_gives_up_after_max_retries(client: KapClient) -> None:
    route = respx.get(f"{BASE}/tr/api/member/filter/AKCAL").respond(503)
    with pytest.raises(KapError):
        client.resolve_member("AKCAL")
    assert route.call_count == 4  # first try + 3 retries


@respx.mock
def test_non_retryable_status_raises_immediately(client: KapClient) -> None:
    route = respx.get(f"{BASE}/tr/api/member/filter/AKCAL").respond(404)
    with pytest.raises(KapError):
        client.resolve_member("AKCAL")
    assert route.call_count == 1


def test_dates_are_istanbul_aware_and_dash_placeholders_become_none() -> None:
    from app.services.kap_client import DisclosureSummary

    item = DisclosureSummary.model_validate(
        {
            "disclosureIndex": 1,
            "publishDate": "30.09.2026 16:00:41",
            "kapTitle": "X",
            "summary": "-",
            "subject": "",
        }
    )
    assert item.publish_date.utcoffset() is not None
    assert str(item.publish_date.tzinfo) == "Europe/Istanbul"
    assert item.summary is None
    assert item.subject is None


def test_unrecognised_date_format_is_rejected() -> None:
    from pydantic import ValidationError

    from app.services.kap_client import DisclosureSummary

    with pytest.raises(ValidationError):
        DisclosureSummary.model_validate(
            {"disclosureIndex": 1, "publishDate": "2026-09-30T16:00:41", "kapTitle": "X"}
        )


def test_attachment_extension_is_sanitised_and_obj_id_validated() -> None:
    from pydantic import ValidationError

    from app.services.kap_client import Attachment

    evil = Attachment.model_validate(
        {"objId": "abc123", "fileName": "x.pdf", "fileExtension": "../../etc"}
    )
    assert evil.extension == "pdf"  # falls back to the file name's suffix
    weird = Attachment.model_validate({"objId": "abc", "fileName": "noext", "fileExtension": None})
    assert weird.extension == "bin"
    assert (
        Attachment.model_validate(
            {"objId": "a", "fileName": "r.XLSX", "fileExtension": "XLSX"}
        ).extension
        == "xlsx"
    )
    with pytest.raises(ValidationError):
        Attachment.model_validate({"objId": "../x", "fileName": "a.pdf"})


def test_settings_reject_unsafe_values() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(max_retries=-1)
    with pytest.raises(ValidationError):
        Settings(min_delay_s=0.1)


def test_unwrap_java_bytes_non_pdf_payload() -> None:
    xlsx = b"PK\x03\x04 spreadsheet bytes"
    assert unwrap_java_bytes(java_wrap(xlsx)) == xlsx


@respx.mock
def test_resolve_member_rejects_ambiguous_match(client: KapClient) -> None:
    rows = MEMBER
    other = {**rows[0], "mkkMemberOid": "other", "title": "BAŞKA A.Ş."}
    respx.get(f"{BASE}/tr/api/member/filter/AKCAL").respond(json=[rows[0], other])
    with pytest.raises(KapError, match="BAŞKA"):
        client.resolve_member("AKCAL")


@respx.mock
def test_list_disclosures_refuses_truncated_window(client: KapClient) -> None:
    row = LISTING[0]
    rows = [{**row, "disclosureIndex": i} for i in range(2000)]
    respx.post(f"{BASE}/tr/api/disclosure/members/byCriteria").respond(json=rows)
    with pytest.raises(KapError, match="2000"):
        client.list_disclosures(OID, date(2026, 9, 1), date(2026, 9, 30))


@respx.mock
def test_non_json_success_response_raises(client: KapClient) -> None:
    respx.get(f"{BASE}/tr/api/member/filter/AKCAL").respond(
        200, text="<html>challenge</html>", headers={"Content-Type": "text/html"}
    )
    with pytest.raises(KapError, match="expected JSON"):
        client.resolve_member("AKCAL")


@respx.mock
def test_waf_rejection_666_is_retried(client: KapClient) -> None:
    route = respx.get(f"{BASE}/tr/api/member/filter/AKCAL")
    route.side_effect = [
        httpx.Response(666),
        httpx.Response(200, json=MEMBER),
    ]
    client.resolve_member("AKCAL")
    assert route.call_count == 2


@respx.mock
def test_retry_after_is_capped_and_http_dates_fall_back(
    client: KapClient, clock: FakeClock
) -> None:
    route = respx.get(f"{BASE}/tr/api/member/filter/AKCAL")
    route.side_effect = [
        httpx.Response(503, headers={"Retry-After": "3600"}),
        httpx.Response(503, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}),
        httpx.Response(200, json=MEMBER),
    ]
    client.resolve_member("AKCAL")
    assert clock.sleeps[0] == client.settings.retry_after_cap_s
    assert clock.sleeps[1] == 2.0  # backoff_base * 2**1


@respx.mock
def test_warm_session_reads_cookies_without_downloading_body(client: KapClient) -> None:
    class ExplodingStream(httpx.SyncByteStream):
        def __iter__(self):  # type: ignore[no-untyped-def]
            raise AssertionError("warm_session must not read the page body")

    respx.get(f"{BASE}/tr/bildirim-sorgu").respond(
        200, headers={"Set-Cookie": "sid=abc; Path=/"}, stream=ExplodingStream()
    )
    client.warm_session()
    assert client._http.cookies.get("sid") == "abc"


@respx.mock
def test_warm_session_failure_is_not_fatal(client: KapClient) -> None:
    respx.get(f"{BASE}/tr/bildirim-sorgu").mock(side_effect=httpx.ReadTimeout("slow"))
    client.warm_session()  # logs and carries on; the JSON endpoints work without cookies


def test_stalled_request_is_aborted_by_watchdog_and_retried(clock: FakeClock) -> None:
    import threading

    member_rows = MEMBER

    class StallingTransport(httpx.BaseTransport):
        """First request blocks until the client is closed, like a stalled socket read."""

        def __init__(self) -> None:
            self.calls = 0
            self.closed = threading.Event()

        def handle_request(self, request: httpx.Request) -> httpx.Response:
            self.calls += 1
            if self.calls == 1:
                assert self.closed.wait(5), "watchdog never closed the stalled request"
                raise httpx.ReadError("socket closed", request=request)
            return httpx.Response(200, json=member_rows)

        def close(self) -> None:
            self.closed.set()

    transport = StallingTransport()
    settings = Settings(request_deadline_s=0.2, max_retries=2, backoff_base_s=1.0)
    client = KapClient(settings, clock=clock.time, sleep=clock.sleep, transport=transport)
    client._http.cookies.set("sid", "abc")

    member = client.resolve_member("AKCAL")

    assert member.mkk_member_oid == OID
    assert transport.calls == 2
    assert client._http.cookies.get("sid") == "abc"  # session survives the client rebuild


@respx.mock
def test_client_errors_are_permanent_and_server_errors_are_not() -> None:
    from app.services.kap_client import KapPermanentError

    respx.get(f"{BASE}/tr/api/notification/attachment-detail/1").respond(404)
    respx.get(f"{BASE}/tr/api/notification/attachment-detail/2").respond(json=[])
    clock = FakeClock()
    with KapClient(Settings(max_retries=0), clock=clock.time, sleep=clock.sleep) as client:
        with pytest.raises(KapPermanentError):
            client.get_detail_raw(1)
        with pytest.raises(KapPermanentError):
            client.get_detail_raw(2)
