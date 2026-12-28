from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

import yaml

from app.services import status
from app.services.event_radar import RULES_PATH
from app.services.report_identity import period_label
from app.services.status import (
    Source,
    decide_measure,
    measure_kind,
    parse_measure,
)

SHORT = (
    "Sermaye Piyasası Kurulu kararı uyarınca devreye alınan Volatilite Bazlı Tedbir Sistemi "
    "(VBTS) kapsamında ALFAX.E payları 02/12/2026 tarihli işlemlerden (seans başından) "
    "31/12/2026 tarihli işlemlere (seans sonuna) kadar açığa satışa ve kredili işlemlere konu "
    "edilemeyecektir. Not: VBTS kapsamında getirilen tedbirler ayrıca değerlendirilir."
)
GROSS = (
    "Sermaye Piyasası Kurulu kararı uyarınca devreye alınan Volatilite Bazlı Tedbir Sistemi "
    "(VBTS) kapsamında BETAX.E, GAMAX.E, DELTA.E ve EPSIL.E paylarında 30/11/2026 tarihli "
    "işlemlerden (seans başından) 29/12/2026 tarihli işlemlere (seans sonuna) kadar brüt takas "
    "uygulanacaktır. İlgili payda halihazırda uygulanmakta olan tedbirler de devam edecektir."
)
ORDERS = (
    "Sermaye Piyasası Kurulu kararı uyarınca devreye alınan Volatilite Bazlı Tedbir Sistemi "
    "(VBTS) kapsamında ZETAX.E ve THETA.E payları 06/03/2026 tarihli işlemlerden (seans "
    "başından) 03/04/2026 tarihli işlemlere (seans sonuna) kadar emir paketi tedbiri ile işlem "
    "görecektir. Emir paketi tedbiri, kısıtlamaları kapsamaktadır."
)
SINGLE = (
    "Sermaye Piyasası Kurulu kararı uyarınca devreye alınan Volatilite Bazlı Tedbir Sistemi "
    "(VBTS) kapsamında THETA.E payları 27/10/2025 tarihli işlemlerden (seans başından) "
    "26/11/2025 tarihli işlemlere (seans sonuna) kadar tek fiyat işlem yöntemi ile işlem "
    "görecektir. İlgili payda önceki aşamalarda tanımlanan tedbirler de (açığa satış ve "
    "kredili işlem yasağı, brüt takas ve emir paketi tedbirleri) devam edecektir."
)
SRC = Source("measure", "id", 1, datetime(2026, 12, 1, 12, tzinfo=UTC))


def test_a_notice_names_its_rung_and_dates() -> None:
    m, lift = parse_measure("ALFAX", SHORT, SRC)
    assert lift is None and m is not None
    assert (m.kind, m.start, m.end) == (
        "Açığa satış ve kredili işlem yasağı", date(2026, 12, 2), date(2026, 12, 31),
    )  # fmt: skip
    m, _ = parse_measure("GAMAX", GROSS, SRC)
    assert m is not None and m.kind == "Brüt takas" and m.end == date(2026, 12, 29)
    m, _ = parse_measure("THETA", ORDERS, SRC)
    assert m is not None and m.kind == "Emir paketi tedbiri"
    m, _ = parse_measure("THETA", SINGLE, SRC)
    assert m is not None and m.kind == "Tek fiyat yöntemi" and m.end == date(2025, 11, 26)


def test_a_notice_counts_only_for_the_codes_in_its_first_sentence() -> None:
    assert parse_measure("OTHER", GROSS, SRC) == (None, None)
    later = SHORT.replace("ALFAX.E payları", "XXXXX.E payları") + " ALFAX.E de anılmıştır."
    assert parse_measure("ALFAX", later, SRC) == (None, None)
    assert parse_measure("ALFAX", "ALFAX.E sırası geçici olarak işleme kapatılmıştır.", SRC) == (
        None, None,
    )  # fmt: skip
    assert measure_kind("Volatilite Bazlı Tedbir Sistemi kapsamında bir şey yapılacaktır.") is None


def test_a_lift_is_read_from_the_first_sentence() -> None:
    lifted = (
        "Sermaye Piyasası Kurulu kararı uyarınca devreye alınan Volatilite Bazlı Tedbir "
        "Sistemi (VBTS) kapsamında ALFAX.E paylarına uygulanan tedbir 10/12/2026 tarihli "
        "işlemlerden itibaren kaldırılmıştır."
    )
    m, on = parse_measure("ALFAX", lifted, SRC)
    assert m is None and on == date(2026, 12, 10)


def _n(kind: str, published: int, start: int, end: int) -> Any:
    base = datetime(2026, 12, 1, 12, tzinfo=UTC)
    src = Source("measure", f"id{published}", published, base + timedelta(days=published))
    day = date(2026, 12, 1)
    return status._Notice(src, kind, day + timedelta(days=start), day + timedelta(days=end))


def test_decide_measure_boundaries() -> None:
    m = _n("Brüt takas", 0, 2, 12)
    for as_of, expected in [
        (date(2026, 12, 2), "upcoming"),
        (date(2026, 12, 3), "in_force"),
        (date(2026, 12, 10), "in_force"),
    ]:
        assert decide_measure([m], [], [], as_of)[0] == expected
    assert decide_measure([m], [], [], date(2026, 12, 13))[0] == "in_force"
    assert decide_measure([m], [], [], date(2026, 12, 14))[0] == "ended"


def test_decide_measure_latest_start_wins_and_lifts_end() -> None:
    a, b = _n("Açığa satış", -20, -19, 20), _n("Brüt takas", -2, 5, 25)
    early = date(2026, 12, 3)
    assert decide_measure([a, b], [], [], early)[1].kind == "Açığa satış"  # type: ignore[union-attr]
    later = date(2026, 12, 10)
    assert decide_measure([a, b], [], [], later)[1].kind == "Brüt takas"  # type: ignore[union-attr]
    lift = [(a.source.published_at + timedelta(days=5), date(2026, 12, 5))]
    assert decide_measure([a], lift, [], early)[0] == "in_force"  # until the lift's day
    state, n, _ = decide_measure([a], lift, [], later)
    assert (state, n and n.end) == ("ended", date(2026, 12, 5))
    # a lift published before the measure does not end it
    old = [(a.source.published_at - timedelta(days=5), date(2026, 11, 20))]
    assert decide_measure([a], old, [], early)[0] == "in_force"


def test_an_unreadable_notice_blocks_a_claim_of_absence() -> None:
    today = date(2026, 12, 10)
    unreadable = [datetime(2026, 12, 1, tzinfo=UTC)]
    assert decide_measure([], [], unreadable, today)[0] == "no_data"
    a = _n("Brüt takas", -20, -19, -15)
    assert decide_measure([a], [], unreadable, today)[0] == "no_data"  # later than a
    live = _n("Brüt takas", -20, -19, 20)
    state, _, notes = decide_measure([live], [], unreadable, today)
    assert state == "in_force" and notes == ["Daha yeni bir duyurunun metni okunamadı."]


def test_period_labels() -> None:
    assert period_label(2026, 3) == "2026/9 aylık"
    assert period_label(2025, 4) == "2025 yıllık"


def test_months_take_their_suffix() -> None:
    today = date(2026, 12, 6)
    assert status.until(date(2026, 1, 14), today) == "14 Ocak'a kadar"
    assert status.until(date(2026, 9, 3), today) == "3 Eylül'e kadar"
    assert status.until(date(2027, 1, 14), today) == "14 Ocak 2027 tarihine kadar"
    assert status.on_day(date(2026, 12, 3), today) == "3 Aralık'ta"
    assert status.on_day(date(2026, 4, 3), today) == "3 Nisan'da"
    assert status.on_day(date(2026, 8, 3), today) == "3 Ağustos'ta"
    assert status.on_day(date(2025, 12, 3), today) == "3 Aralık 2025 tarihinde"


def test_the_audit_pattern_copies_equal_the_event_rules() -> None:
    types = yaml.safe_load(RULES_PATH.read_bytes())["types"]
    assert types["audit_qualified"]["text"] == [
        f"(sınırlı olumlu|şartlı|koşullu) {status.AUDIT_HEADING}"
    ]
    assert types["audit_disclaimer"]["text"] == [
        "(görüş|sonuç) bildirmekten kaçınmanın dayanağı",
        f"olumsuz {status.AUDIT_HEADING}",
    ]


def test_no_wording_reads_as_advice() -> None:
    blocked = {"al", "sat", "tut", "tavsiye", "öneri", "buy", "sell", "hold", "recommendation"}
    sample = [
        status._measure_text(_n("Brüt takas", 0, 1, 10), s, date(2026, 12, 6))
        for s in ("in_force", "upcoming", "ended")
    ]
    sample += [status.NO_DATA, "Yürürlükte tedbir yok", "Olumlu görüş (2025 yıllık)"]
    words = {w.lower() for text in sample for w in re.findall(r"[\wçğıöşüÇĞİÖŞÜ]+", text)}
    assert not words & blocked
