"""Save one company's KAP filings to a folder that ``import_export`` reads.

    member.json                the company
    list.json                  the filings, oldest first
    raw/{index}.json           each filing as kap.org.tr returned it
    attachments/{index}_{n}.*  its files

Files already saved are not requested again, so a run that failed can be repeated.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Protocol

from app.services.kap_client import DisclosureDetail, DisclosureSummary, KapError, KapMember


class Source(Protocol):
    def resolve_member(self, ticker: str) -> KapMember: ...
    def list_disclosures(
        self, member_oid: str, start: date, end: date
    ) -> list[DisclosureSummary]: ...
    def get_detail_raw(self, disclosure_index: int) -> dict[str, Any]: ...
    def download_attachment(self, obj_id: str) -> bytes: ...


@dataclass
class FetchStats:
    filings: int = 0
    details: int = 0
    attachments: int = 0
    failed: list[str] = field(default_factory=list)


def fetch_company(
    source: Source,
    ticker: str,
    start: date,
    end: date,
    folder: Path,
    *,
    report: Callable[[str], None] = lambda _: None,
) -> FetchStats:
    """A failure on one filing or file is recorded and the rest is still saved."""
    for name in ("raw", "attachments"):
        (folder / name).mkdir(parents=True, exist_ok=True)
    stats = FetchStats()
    member = source.resolve_member(ticker)
    summaries = source.list_disclosures(member.mkk_member_oid, start, end)
    stats.filings = len(summaries)
    known = {"ticker": ticker.upper(), **member.model_dump(by_alias=True)}
    _write(folder / "member.json", _json(known))
    _write(folder / "list.json", _json([s.model_dump(mode="json") for s in summaries]))
    for n, summary in enumerate(summaries, start=1):
        index = summary.disclosure_index
        report(f"[{n}/{len(summaries)}] {index} {summary.subject or ''}")
        try:
            detail = _detail(source, folder / "raw" / f"{index}.json", index, stats)
        except (KapError, ValueError) as exc:
            stats.failed.append(f"{index}: {exc}")
            continue
        for position, attachment in enumerate(detail.attachments, start=1):
            path = folder / "attachments" / f"{index}_{position}.{attachment.extension}"
            if path.exists():
                continue
            try:
                content = source.download_attachment(attachment.obj_id)
                if attachment.extension == "pdf" and not content.startswith(b"%PDF"):
                    raise KapError(f"expected a PDF, got {content[:16]!r}")
            except KapError as exc:
                stats.failed.append(f"{index}: {attachment.file_name}: {exc}")
                continue
            _write(path, content)
            stats.attachments += 1
    return stats


def _detail(source: Source, path: Path, index: int, stats: FetchStats) -> DisclosureDetail:
    if path.exists():
        try:
            return DisclosureDetail.model_validate_json(path.read_bytes())
        except ValueError:
            pass  # damaged: request it again
    raw = source.get_detail_raw(index)
    detail = DisclosureDetail.model_validate(raw)
    _write(path, _json(raw))
    stats.details += 1
    return detail


def _write(path: Path, content: bytes) -> None:
    part = path.with_name(path.name + ".part")
    part.write_bytes(content)
    os.replace(part, path)


def _json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, indent=1).encode()
