"""HTTP client for the kap.org.tr disclosure endpoints."""

from __future__ import annotations

import calendar
import logging
import re
import struct
import threading
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any, Self, TypeVar
from zoneinfo import ZoneInfo

import httpx
from pydantic import AliasPath, AwareDatetime, BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

from app.config import Settings
from app.services.text_hygiene import fix_apostrophes

ISTANBUL = ZoneInfo("Europe/Istanbul")


RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504, 666})  # 666: KAP WAF rejection
JAVA_STREAM_MAGIC = b"\xac\xed\x00\x05"
LIST_ROW_CAP = 2000
_SAFE_EXTENSION = re.compile(r"[a-z0-9]{1,10}")

log = logging.getLogger(__name__)
_T = TypeVar("_T")


class KapError(RuntimeError):
    pass


class KapPermanentError(KapError):
    """Retrying cannot help: a client error (4xx other than 429), an empty detail, or a file in an
    encoding we do not recognise."""


def _parse_kap_datetime(value: Any) -> Any:
    """KAP uses 'DD.MM.YYYY HH:MM:SS' in lists and 'YYYY.MM.DD HH:MM:SS' in details."""
    if not isinstance(value, str):
        return value
    for fmt in ("%d.%m.%Y %H:%M:%S", "%Y.%m.%d %H:%M:%S"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=ISTANBUL)
        except ValueError:
            continue
    try:  # ISO 8601 with offset, as written by model_dump(mode="json") in local exports
        parsed = datetime.fromisoformat(value)
    except ValueError:
        parsed = None
    if parsed is not None and parsed.tzinfo is not None:
        return parsed
    raise ValueError(f"unrecognised KAP date: {value!r}")


def _codes(value: Any) -> set[str]:
    return {c.strip().upper() for c in str(value or "").split(",") if c.strip()}


def _blank_to_none(value: Any) -> Any:
    """KAP uses '-' or '' where a field has no value."""
    if isinstance(value, str) and value.strip() in ("", "-"):
        return None
    return fix_apostrophes(value) if isinstance(value, str) else value


class _KapModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, extra="allow", frozen=True
    )


KNOWN_SHARE_TICKERS = frozenset({"ISCTR"})


class KapMember(_KapModel):
    company_code: str
    mkk_member_oid: str
    title: str
    perma_link: str | None = None


class DisclosureSummary(_KapModel):
    disclosure_index: int
    publish_date: AwareDatetime
    kap_title: str
    subject: str | None = None
    summary: str | None = None
    disclosure_class: str | None = None
    disclosure_type: str | None = None
    disclosure_category: str | None = None
    related_stocks: str | None = None
    stock_codes: str | None = None
    attachment_count: int = 0
    # reports: the period they cover ("9 Aylık", 2025) and KAP's own flag for a filing made after
    # its legal deadline
    year: int | None = None
    rule_type: str | None = None
    is_late: bool = False

    _parse_date = field_validator("publish_date", mode="before")(_parse_kap_datetime)
    _blanks = field_validator("subject", "summary", "rule_type", mode="before")(_blank_to_none)

    @property
    def source_url(self) -> str:
        return f"https://www.kap.org.tr/tr/Bildirim/{self.disclosure_index}"


class Attachment(_KapModel):
    obj_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    file_name: str
    file_extension: str | None = None

    @property
    def extension(self) -> str:
        """Lower-case extension safe to use in a local file name; 'bin' if unknown."""
        suffix = self.file_name.rsplit(".", 1)[1] if "." in self.file_name else None
        for candidate in (self.file_extension, suffix):
            ext = (candidate or "").strip().lstrip(".").lower()
            if _SAFE_EXTENSION.fullmatch(ext):
                return ext
        return "bin"


class DisclosureDetail(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    disclosure_id: str = Field(
        validation_alias=AliasPath("disclosure", "disclosureBasic", "disclosureId")
    )
    disclosure_index: int = Field(
        validation_alias=AliasPath("disclosure", "disclosureBasic", "disclosureIndex")
    )
    title: str | None = Field(
        None, validation_alias=AliasPath("disclosure", "disclosureBasic", "title")
    )
    company_title: str | None = Field(
        None, validation_alias=AliasPath("disclosure", "disclosureBasic", "companyTitle")
    )
    summary: str | None = Field(
        None, validation_alias=AliasPath("disclosure", "disclosureBasic", "summary")
    )
    publish_date: AwareDatetime = Field(
        validation_alias=AliasPath("disclosure", "disclosureBasic", "publishDate")
    )
    body_html: list[str] = Field(default_factory=list, validation_alias="disclosureBody")
    attachments: list[Attachment] = Field(default_factory=list)

    _parse_date = field_validator("publish_date", mode="before")(_parse_kap_datetime)
    _blanks = field_validator("summary", mode="before")(_blank_to_none)


def month_windows(start: date, end: date) -> list[tuple[date, date]]:
    """Split [start, end] into calendar-month windows."""
    if end < start:
        raise ValueError(f"end {end} is before start {start}")
    windows: list[tuple[date, date]] = []
    cursor = start
    while cursor <= end:
        last_day = calendar.monthrange(cursor.year, cursor.month)[1]
        window_end = min(date(cursor.year, cursor.month, last_day), end)
        windows.append((cursor, window_end))
        cursor = window_end + timedelta(days=1)
    return windows


def unwrap_java_bytes(blob: bytes) -> bytes:
    """Return the file bytes from KAP's Java-serialised byte[] download wrapper."""
    if not blob.startswith(JAVA_STREAM_MAGIC):
        return blob
    marker = blob.find(b"xp")
    if marker != -1 and marker + 6 <= len(blob):
        (length,) = struct.unpack(">I", blob[marker + 2 : marker + 6])
        payload_start = marker + 6
        if payload_start + length == len(blob):
            return blob[payload_start:]
    pdf_start = blob.find(b"%PDF")
    if pdf_start == -1:
        raise KapPermanentError("unrecognised attachment encoding")
    return blob[pdf_start:]


class KapClient:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.settings = settings or Settings()
        self._clock = clock
        self._sleep = sleep
        self._last_request_at: float | None = None
        self._transport = transport
        self._http = self._new_http()

    def _new_http(self, cookies: httpx.Cookies | None = None) -> httpx.Client:
        base = self.settings.base_url.rstrip("/")
        return httpx.Client(
            base_url=base,
            timeout=self.settings.timeout_s,
            follow_redirects=True,
            transport=self._transport,
            cookies=cookies,
            headers={
                "User-Agent": self.settings.user_agent,
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "tr-TR,tr;q=0.9",
                "Referer": f"{base}/tr/bildirim-sorgu",
            },
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def warm_session(self) -> None:
        """Pick up the session cookies the search page sets, without downloading the page."""

        def open_and_close(http: httpx.Client) -> None:
            with http.stream("GET", "/tr/bildirim-sorgu", headers={"Accept": "text/html"}):
                pass  # cookies are stored from the response headers on entry

        self._throttle()
        try:
            self._guarded(open_and_close)
        except httpx.HTTPError as exc:
            log.warning("session warm-up failed (%s); continuing without cookies", exc)

    def resolve_member(self, ticker: str) -> KapMember:
        rows = self._json("GET", f"/tr/api/member/filter/{ticker.upper()}")
        if not rows:
            raise KapError(f"no KAP member found for ticker {ticker!r}")
        if len(rows) > 1:
            # the filter matches titles too: keep the member whose own codes include the ticker
            exact = [row for row in rows if ticker.upper() in _codes(row.get("companyCode"))]
            if len(exact) != 1:
                titles = ", ".join(str(row.get("title")) for row in rows)
                raise KapError(f"ticker {ticker!r} matches several KAP members: {titles}")
            rows = exact
        return KapMember.model_validate(rows[0])

    def list_disclosures(self, member_oid: str, start: date, end: date) -> list[DisclosureSummary]:
        """All disclosures linked to a member in [start, end], oldest first."""
        seen: dict[int, DisclosureSummary] = {}
        for window_start, window_end in month_windows(start, end):
            body = {
                "fromDate": window_start.isoformat(),
                "toDate": window_end.isoformat(),
                "mkkMemberOidList": [member_oid],
                "subjectList": [],
            }
            rows = self._json("POST", "/tr/api/disclosure/members/byCriteria", json=body)
            if len(rows) >= LIST_ROW_CAP:
                raise KapError(
                    f"{window_start}..{window_end} returned {len(rows)} rows, at KAP's "
                    f"{LIST_ROW_CAP}-row cap; results would be truncated"
                )
            for row in rows:
                item = DisclosureSummary.model_validate(row)
                seen.setdefault(item.disclosure_index, item)
        return sorted(seen.values(), key=lambda d: (d.publish_date, d.disclosure_index))

    def get_detail_raw(self, disclosure_index: int) -> dict[str, Any]:
        payload = self._json("GET", f"/tr/api/notification/attachment-detail/{disclosure_index}")
        if not payload:
            raise KapPermanentError(f"empty detail for disclosure {disclosure_index}")
        first: dict[str, Any] = payload[0]
        return first

    def download_attachment(self, obj_id: str) -> bytes:
        response = self._request("GET", f"/tr/api/file/download/{obj_id}", accept="*/*")
        return unwrap_java_bytes(response.content)

    def _json(self, method: str, path: str, *, json: Any = None) -> Any:
        response = self._request(method, path, json=json)
        content_type = response.headers.get("Content-Type", "")
        if "json" not in content_type:
            raise KapError(f"{method} {path}: expected JSON, got {content_type or 'no type'}")
        return response.json()

    def _throttle(self) -> None:
        if self._last_request_at is not None:
            wait = self.settings.min_delay_s - (self._clock() - self._last_request_at)
            if wait > 0:
                self._sleep(wait)
        self._last_request_at = self._clock()

    def _request(
        self,
        method: str,
        path: str,
        *,
        accept: str | None = None,
        json: Any = None,
    ) -> httpx.Response:
        headers = {"Accept": accept} if accept else None
        attempts = self.settings.max_retries + 1
        for attempt in range(attempts):
            self._throttle()
            retry_after: float | None = None
            try:
                response = self._send(method, path, headers=headers, json=json)
            except httpx.TransportError as exc:
                failure = f"{type(exc).__name__}: {exc}"
            else:
                if response.status_code < 400:
                    return response
                if response.status_code not in RETRYABLE_STATUS:
                    raise KapPermanentError(f"{method} {path} -> HTTP {response.status_code}")
                failure = f"HTTP {response.status_code}"
                retry_after = _retry_after_seconds(response)
            if attempt == attempts - 1:
                raise KapError(f"{method} {path} failed after {attempts} attempts ({failure})")
            if retry_after is not None:
                wait = min(retry_after, self.settings.retry_after_cap_s)
            else:
                wait = self.settings.backoff_base_s * 2**attempt
            log.warning("%s %s: %s, retrying in %.0fs", method, path, failure, wait)
            self._sleep(wait)
        raise AssertionError("unreachable")

    def _send(
        self, method: str, path: str, *, headers: dict[str, str] | None, json: Any
    ) -> httpx.Response:
        return self._guarded(lambda http: http.request(method, path, headers=headers, json=json))

    def _guarded(self, call: Callable[[httpx.Client], _T]) -> _T:
        """Run one HTTP exchange under a wall-clock deadline."""
        http = self._http
        fired = threading.Event()

        def abort() -> None:
            fired.set()
            http.close()

        timer = threading.Timer(self.settings.request_deadline_s, abort)
        timer.daemon = True
        timer.start()
        try:
            return call(http)
        except (httpx.TransportError, RuntimeError) as exc:
            if fired.is_set():
                raise httpx.ReadTimeout(
                    f"no response within {self.settings.request_deadline_s:.0f}s"
                ) from exc
            raise
        finally:
            timer.cancel()
            if fired.is_set():
                self._http = self._new_http(cookies=http.cookies)


def _retry_after_seconds(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After")
    if value is None:
        return None
    try:
        return max(float(value), 0.0)
    except ValueError:
        return None
