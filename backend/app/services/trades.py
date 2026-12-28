"""Share trades of insiders and major holders, read from KAP's trade notices."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Literal

from app.services.text_hygiene import fold

TraderKind = Literal["institution", "person_or_company"]

_NUM = r"\d[\d.,]*"
_DATE = re.compile(r"(\d{2})[./](\d{2})[./](\d{4}) tarih")
_AMOUNT = re.compile(
    rf"({_NUM})\s*(?:TL\s+)?(?:adet\s+)?(?:toplam\s+)?nominal\s+(?:tutarl[ıi]\s+|tutar[ıi]nda\s+)?"
    r"(?:pay\s+)?(al[ıi][şs]|al[ıi]m|sat[ıi][şs]|sat[ıi]m)",
    re.IGNORECASE,
)
_FROM_TO = re.compile(rf"({_NUM})\s*%'?[dt][ae]n\s+({_NUM})\s*%")
_LIMIT = re.compile(rf"%\s*({_NUM})\s*sınırına")
_IS = re.compile(rf"%\s*({_NUM})'?(?:d[ıiuü]r|t[ıiuü]r)\b")
_FORM_NAME = re.compile(
    r"Ad Soyad\s*/\s*Ticaret [ÜU]nvanı\s*:\s*(.+?)(?=\s+[A-ZÇĞİÖŞÜ][a-zçğıöşü]+\s*:|\s*$)"
)
# the form's next field labels, where a name captured up to the end of the text stops
_FORM_LABELS = re.compile(r"\s+(?:Tüzel Kişi|Adres|Telefon|Tel\b|E-?posta|Faks|İletişim|Bildirim)")
_RELAY_NAME = re.compile(
    r"Tebliği kapsamında\s+(.+?)\s+tarafından\s+(?:Kuruluşumuza|Şirketimize|Şirketimiz'?e)"
)
# filers that relay or publish others' trades, never trade themselves
_RELAY_FILERS = ("kamuyu aydinlatma platformu", "merkezi kayit", "borsa istanbul", "takasbank")
# the filer reports its own trade: the form's first person, or a fund manager's report of its funds'
# stake before and after
_FIRST_PERSON = re.compile(  # matched on folded text
    r"tarafimca|ortakligimizca|sirketimizce|tarafimizca|kurucusu (bulundugumuz|oldugumuz)"
)
_ISSUER = re.compile(
    r"(?:tarihinde|itibariyle)\s+(.+?)\s+(?:[A-Z] Grubu\s+)?payları ile ilgili olarak"
    r"|portföylerinden\s+(.+?)\s+hisselerinde"
    r"|Bildirime Konu Borsa Şirketi\s*:\s*(.+?)(?=\s+[A-ZÇĞİÖŞÜ][a-zçğıöşü]+\s*:|$)"
)
_INSTITUTION = re.compile(
    r"portföy|portfoy|yatırım fon|yatirim fon|\bbank|banka|securities|capital|international"
    r"|corporation|\bllc\b|\bllp\b|\binc\b|\bplc\b|\bag\b|\bsa\b|group|management|asset"
    r"|menkul|yatırım ortaklığı|yatirim ortakligi|sigorta|emeklilik|\bfund|sachs|morgan|blackrock"
    r"|vanguard|norges|borsa"
)


@dataclass(frozen=True)
class Trade:
    trader: str | None
    kind: TraderKind | None
    issuer: str | None  # whose shares, as the notice names them (None: not stated)
    day: date | None
    bought: float | None  # nominal
    sold: float | None
    stake_before: float | None  # % of capital
    stake_after: float | None


def parse_amount(raw: str) -> float:
    """Turkish ("3.575.060,00") or English ("12,920,869.000") notation; a lone separator followed by
    three digits groups thousands ("100.000", "79,741")."""
    s = raw.strip().rstrip(".,")
    if "," in s and "." in s:
        decimal = "," if s.rfind(",") > s.rfind(".") else "."
        thousands = "." if decimal == "," else ","
        return float(s.replace(thousands, "").replace(decimal, "."))
    sep = "," if "," in s else "." if "." in s else None
    if sep is None:
        return float(s)
    parts = s.split(sep)
    if all(len(p) == 3 for p in parts[1:]):
        return float("".join(parts))
    return float(s.replace(sep, "."))


def _percent(raw: str) -> float:
    s = raw.strip().rstrip(".,")
    return float(s.replace(",", ".")) if s.count(",") == 1 and "." not in s else float(s)


def trader_kind(name: str) -> TraderKind:
    return (
        "institution"
        if _INSTITUTION.search(fold(name)) or _INSTITUTION.search(name.lower())
        else "person_or_company"
    )


FUND_LIST = "Yatırım fonları (MKK eşik listesi)"


def _trader(flat: str, filer: str) -> str | None:
    if m := _FORM_NAME.search(flat):
        return _FORM_LABELS.split(m.group(1))[0].strip(" ,")
    if m := _RELAY_NAME.search(flat):
        return m.group(1).strip()
    if any(r in fold(filer) for r in _RELAY_FILERS):
        return None
    # the filer only when it writes about its own trade (in the first person, or naming itself as
    # the manager of the funds that traded); otherwise unknown, not guessed
    own = _FIRST_PERSON.search(fold(flat)) or _FROM_TO.search(flat)
    first = " ".join(_name_words(filer)[:2])
    named = bool(first) and first in " ".join(_name_words(flat))
    return filer if own or named else None


def _amounts(flat: str) -> tuple[float | None, float | None]:
    bought = sold = None
    # a notice often carries its form twice (in the body and the attachment): each amount once
    for amount, side in dict.fromkeys(_AMOUNT.findall(flat)):
        value = parse_amount(amount)
        if fold(side).startswith("al"):
            bought = (bought or 0) + value
        else:
            sold = (sold or 0) + value
    if bought is None and sold is None:
        return None, None
    return bought or 0, sold or 0


def _stakes(flat: str) -> tuple[float | None, float | None]:
    if m := _FROM_TO.search(flat):
        return _percent(m.group(1)), _percent(m.group(2))
    if m := _LIMIT.search(flat) or _IS.search(flat):
        return None, _percent(m.group(1))
    return None, None


def parse_trade(text: str | None, *, filer: str) -> Trade | None:
    flat = " ".join((text or "").split())
    if not flat:
        return None
    if "12-(4)" in flat:  # MKK's list of funds crossing thresholds: names, no figures we can read
        return Trade(FUND_LIST, "institution", None, None, None, None, None, None)
    trader = _trader(flat, filer)
    m = _DATE.search(flat)
    day = date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None
    bought, sold = _amounts(flat)
    before, after = _stakes(flat)
    if trader is None and bought is None and after is None:
        return None
    m = _ISSUER.search(flat)
    issuer = next((g.strip() for g in m.groups() if g), None) if m else None
    kind = trader_kind(trader) if trader else None
    return Trade(trader, kind, issuer, day, bought, sold, before, after)


def trader_key(name: str) -> str:
    """One trader however a notice writes the name: case, and a trailing "(short name)"."""
    return " ".join(fold(re.sub(r"\s*\([^)]*\)\s*$", "", name)).split())


def _name_words(name: str) -> list[str]:
    """Folded words of a company name, without a leading "CODE /" and "ve", "a.ş."."""
    name = name.split(" / ", 1)[1] if " / " in name[:12] else name
    words = fold(name).replace(".", " ").replace("'", " ").split()
    return [w for w in words if w not in ("ve", "a", "s", "as")]


def same_company(issuer: str, name: str) -> bool:
    a, b = _name_words(issuer), _name_words(name)
    n = min(2, len(a), len(b))
    return n > 0 and a[:n] == b[:n]


from datetime import datetime  # noqa: E402
from typing import Any  # noqa: E402

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from app.models.db import Disclosure, DisclosureCompany  # noqa: E402
from app.services.event_radar import about_company  # noqa: E402


@dataclass(frozen=True)
class TradeNotice:
    disclosure_id: Any
    published_at: datetime
    trade: Trade


async def company_trades(
    session: AsyncSession,
    company_id: Any,
    company_name: str,
    since: datetime,
    cutoff: datetime | None,
) -> list[TradeNotice]:
    query = (
        select(
            Disclosure.id, Disclosure.published_at, Disclosure.filer_name, Disclosure.parsed_text
        )
        .join(DisclosureCompany, DisclosureCompany.disclosure_id == Disclosure.id)
        .where(
            DisclosureCompany.company_id == company_id,
            DisclosureCompany.event_types.contains(["insider_trade"]),
            Disclosure.published_at > since,
            about_company(),
        )
        .order_by(Disclosure.published_at.desc())
    )
    if cutoff is not None:
        query = query.where(Disclosure.published_at <= cutoff)
    notices = []
    for d_id, published, filer, text in (await session.execute(query)).all():
        trade = parse_trade(text, filer=filer)
        if trade is None:
            continue
        if trade.issuer and not same_company(trade.issuer, company_name):
            continue
        notices.append(TradeNotice(d_id, published, trade))
    return notices
