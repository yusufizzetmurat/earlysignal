"""Report period ends and SPK extension notices: the readers."""

from __future__ import annotations

from datetime import date

import pytest

from app.services.company_matcher import name_key
from app.services.report_periods import (
    ACTIVITY,
    FINANCIAL,
    calendar_period_end,
    clean_name,
    fiscal_shift,
    label_period_end,
    loose_key,
    parse_extension_notice,
    parse_header,
    period_end_from_body,
    place_stated,
    plausible_end,
    shift_of,
)

STATEMENT_HEAD = (
    '<td align="center" class="context-header" column-id="4"><div><div class="gwt-HTML '
    'multi-language-content content-tr" style="display: block;">Dipnot Referansı</div></div>'
    '</td><td align="center" class="context-header" column-id="5"><div><div class="gwt-HTML '
    'multi-language-content content-tr" style="display: block;">Cari Dönem<br/>30.09.2026'
    '</div><div class="gwt-HTML multi-language-content content-en" style="display: none;">'
    'Current Period<br/>30.09.2026</div></div></td><td align="center" class="context-header" '
    'column-id="6"><div><div class="gwt-HTML multi-language-content content-tr" '
    'style="display: block;">Önceki Dönem<br/>31.03.2026</div></div></td>'
)


def test_the_period_end_is_the_current_period_of_the_statements() -> None:
    assert period_end_from_body(STATEMENT_HEAD) == date(2026, 9, 30)
    assert period_end_from_body(" Cari Dönem 31.12.2025 Current Period ") == date(2025, 12, 31)


@pytest.mark.parametrize(
    "body",
    [
        None,
        "",
        "Finansal Tablo Niteliği Konsolide ... 01.01.2024-31.03.2024 dönemine ait faaliyet "
        "raporumuz ilişikte pdf olarak sunulmuştur.",
        "Cari Dönem<br/>31.02.2026",  # not a day
    ],
)
def test_no_period_end_without_the_statements(body: str | None) -> None:
    assert period_end_from_body(body) is None


def test_only_the_head_of_the_body_is_read() -> None:
    assert period_end_from_body("x" * 30_000 + "Cari Dönem 30.09.2026") is None


# label -> period end, from the working database
FISCAL = [
    (2026, 3, date(2026, 9, 30), 0),
    (2026, 2, date(2026, 9, 30), 3),
    (2025, 4, date(2026, 3, 31), 3),
    (2025, 4, date(2026, 3, 31), 3),
    (2025, 4, date(2026, 1, 31), 1),
    (2026, 2, date(2026, 7, 31), 1),
    (2025, 4, date(2026, 4, 30), 4),
    (2025, 4, date(2026, 5, 31), 5),
    (2023, 3, date(2024, 2, 29), 5),  # a leap year's February
    (2024, 3, date(2025, 2, 28), 5),
    (2025, 4, date(2026, 6, 30), 6),
    (2025, 2, date(2025, 12, 31), 6),
]


@pytest.mark.parametrize(("year", "term", "end", "shift"), FISCAL)
def test_a_label_is_placed_by_the_companys_fiscal_shift(
    year: int, term: int, end: date, shift: int
) -> None:
    assert shift_of(year, term, end) == shift
    assert label_period_end(year, term, shift) == end


def test_the_calendar_period_end() -> None:
    assert calendar_period_end(2026, 1) == date(2026, 3, 31)
    assert calendar_period_end(2025, 4) == date(2025, 12, 31)


def test_a_period_end_that_is_not_a_month_end_has_no_shift() -> None:
    assert shift_of(2026, 2, date(2026, 6, 15)) is None


def test_the_fiscal_shift_is_the_majority_of_the_companys_reports() -> None:
    assert fiscal_shift([3, 3, 3, 3]) == 3
    assert fiscal_shift([0, 0, 0, 0, 0, 12, 12]) == 0
    assert fiscal_shift([0, 3]) is None  # no majority: not placed
    assert fiscal_shift([]) is None
    assert fiscal_shift([None, None]) is None


def test_a_period_end_after_the_reports_own_day_is_not_plausible() -> None:
    assert not plausible_end(date(2026, 6, 30), 2025, 2, {0}, date(2025, 8, 16))
    assert plausible_end(date(2025, 6, 30), 2025, 2, {0}, date(2025, 8, 18))
    assert plausible_end(date(2025, 6, 30), 2025, 2, {0}, date(2025, 6, 30))  # that day


def test_a_period_end_far_from_its_label_is_not_plausible() -> None:
    # a year early for its label: within the report's day, but not what the label means
    assert not plausible_end(date(2024, 6, 30), 2025, 2, {0}, date(2025, 8, 16))
    assert not plausible_end(date(2025, 3, 31), 2025, 2, {0}, None)  # a quarter off
    assert plausible_end(date(2025, 3, 31), 2025, 1, {0, 6}, date(2025, 5, 12))
    assert plausible_end(date(2025, 9, 30), 2025, 1, {0, 6}, date(2025, 11, 10))
    assert not plausible_end(date(2025, 9, 30), 2025, 1, {0, 6}, date(2025, 5, 12))
    assert plausible_end(date(2026, 3, 31), None, None, {0}, date(2026, 4, 28))


ONE_COMPANY = """30.09.2026 tarihli finansal raporların KAP'a bildirimi ile ilgili olarak ek süre verilmesi Sermaye Piyasası Kurulu tarafından uygun görülen şirket aşağıda yer almaktadır.
-Ceviz Savunma Teknoloji ve Ticaret A.Ş. (29.12.2026 (dahil) tarihine kadar.)"""

TWO_HEADERS = """31.12.2022 tarihli finansal raporların KAP'a bildirimi ile ilgili olarak ek süre verilmesi Sermaye Piyasası Kurulu tarafından uygun görülen şirketler aşağıda yer almaktadır.
- Doruk Matbaacılık Kağıtçılık Kırtasiyecilik Ticaret ve Sanayi A.Ş. (13.03.2023 (dahil) tarihine kadar)
- Ekin Holding A.Ş. (07.03.2023 (dahil) tarihine kadar)
2022 yılına ait faaliyet raporunun KAP'a bildirimi ile ilgili olarak ek süre verilmesi Sermaye Piyasası Kurulu tarafından uygun görülen şirket aşağıda yer almaktadır.
- Fener İletişim Hizmetleri A.Ş. (31.03.2023 (dahil) tarihine kadar)"""

NO_DASH = """31.12.2022 tarihli finansal raporların KAP'a bildirimi ile ilgili olarak ek süre verilmesi Sermaye Piyasası Kurulu tarafından uygun görülen şirketler aşağıda yer almaktadır.
Gümüşdere Yatırım Holding A.Ş. (27.03.2023 (dahil) tarihine kadar).
Hisar Fabrikaları Türk A.Ş. 20.03.2023 (dahil) tarihine kadar).
Ilgaz Birleşik Mensucat Tic. ve San. A.Ş. (5.04.2023 (dahil) tarihine kadar)."""

DATIVE = """01.01.2023 - 30.09.2023 tarihli finansal raporların KAP'a bildirimi ile ilgili olarak ek süre verilmesi Sermaye Piyasası Kurulu tarafından uygun görülen şirketler aşağıda yer almaktadır.
- Kavak Yapı Malzemeleri Sanayi ve Ticaret A.Ş.' ne (03.11.2023 (dahil) tarihine kadar.)"""

THREE_PERIODS = """31.03.2025, 30.06.2025 ve 30.09.2025 tarihli finansal raporların KAP'a bildirimi ile ilgili olarak ek süre verilmesi Sermaye Piyasası Kurulu tarafından uygun görülen şirket aşağıda yer almaktadır.
-Lale Tekstil A.Ş. (30.12.2025 (dahil) tarihine kadar.)"""

SPECIAL_PERIOD = """30.06.2026 tarihli finansal raporların KAP'a bildirimi ile ilgili olarak ek süre verilmesi Sermaye Piyasası Kurulu tarafından uygun görülen şirketler aşağıda yer almaktadır.
-Mercan Holding A.Ş. (15.10.2024(dahil) tarihine kadar).
-Nar Tarım Gıda Sanayi ve Ticaret A.Ş. (12 Aylık Özel Hesap Dönemi) (30.09.2026 (dahil) tarihine kadar.)"""

NO_HEADER = """- Ovasöke Söke Çimento Sanayii T.A.Ş. (04.04.2025 (dahil) tarihine kadar).
- Pınar Altın İşletmeleri A.Ş. (17.03.2025 (dahil) tarihine kadar)."""


def test_a_notice_names_the_company_its_period_and_its_last_day() -> None:
    parsed = parse_extension_notice(ONE_COMPANY)
    assert not parsed.unreadable
    [m] = parsed.mentions
    assert (m.name, m.extended_to, m.period.ends, m.period.kind) == (
        "Ceviz Savunma Teknoloji ve Ticaret A.Ş.",
        date(2026, 12, 29),
        (date(2026, 9, 30),),
        FINANCIAL,
    )


def test_each_header_sets_the_period_of_the_lines_below_it() -> None:
    parsed = parse_extension_notice(TWO_HEADERS)
    got = [(m.name, m.period.ends, m.period.annual_year, m.period.kind) for m in parsed.mentions]
    assert got == [
        (
            "Doruk Matbaacılık Kağıtçılık Kırtasiyecilik Ticaret ve Sanayi A.Ş.",
            (date(2022, 12, 31),),
            None,
            FINANCIAL,
        ),
        ("Ekin Holding A.Ş.", (date(2022, 12, 31),), None, FINANCIAL),
        # the activity report of a year: its period end comes from the company's calendar
        ("Fener İletişim Hizmetleri A.Ş.", (), 2022, ACTIVITY),
    ]


def test_kaps_variants_of_a_line_are_read() -> None:
    parsed = parse_extension_notice(NO_DASH)
    assert [(m.name, m.extended_to) for m in parsed.mentions] == [
        ("Gümüşdere Yatırım Holding A.Ş.", date(2023, 3, 27)),
        ("Hisar Fabrikaları Türk A.Ş.", date(2023, 3, 20)),  # no opening parenthesis
        ("Ilgaz Birleşik Mensucat Tic. ve San. A.Ş.", date(2023, 4, 5)),
    ]
    [dative] = parse_extension_notice(DATIVE).mentions
    assert dative.name == "Kavak Yapı Malzemeleri Sanayi ve Ticaret A.Ş."
    assert dative.period.ends == (date(2023, 9, 30),)  # a range: its end, not its start
    first, second = parse_extension_notice(SPECIAL_PERIOD).mentions
    assert first.extended_to == date(2024, 10, 15)  # no space before "(dahil)"
    assert second.name == "Nar Tarım Gıda Sanayi ve Ticaret A.Ş."


def test_a_header_may_name_several_periods() -> None:
    [m] = parse_extension_notice(THREE_PERIODS).mentions
    assert m.period.ends == (date(2025, 3, 31), date(2025, 6, 30), date(2025, 9, 30))


def test_lines_without_a_header_are_reported_not_guessed() -> None:
    parsed = parse_extension_notice(NO_HEADER)
    assert parsed.mentions == []
    assert len(parsed.unreadable) == 2
    assert all(line.startswith("(no header)") for line in parsed.unreadable)


PAST_PERIOD = """31.03.2025 tarihli finansal raporların KAP'a bildirimi ile ilgili olarak ek süre verilmesi Sermaye Piyasası Kurulu tarafından uygun görülen şirketler aşağıda yer almaktadır.
- SELVİ YATIRIM HOLDİNG A.Ş. (22.05.2025 (dahil) tarihine kadar.)
30.09.2024 tarihli finansal raporların KAP'a bildirimi ile ilgili olarak ek süre verilmesi Sermaye Piyasası Kurulu tarafından uygun görülen şirket aşağıda yer almaktadır.
- TEPE GIDA SANAYİ VE TİCARET A.Ş. (12.06.2025 (dahil) tarihine kadar.)"""


def test_a_notice_is_stored_as_it_reads_even_when_it_names_a_past_period() -> None:
    first, second = parse_extension_notice(PAST_PERIOD).mentions
    assert first.period.ends == (date(2025, 3, 31),)
    assert (second.name, second.period.ends, second.extended_to) == (
        "TEPE GIDA SANAYİ VE TİCARET A.Ş.",
        (date(2024, 9, 30),),
        date(2025, 6, 12),
    )


@pytest.mark.parametrize(
    ("header", "ends", "term", "year"),
    [
        (
            "01.07.2022 – 31.12.2022 dönemi 6 aylık finansal raporların KAP'a bildirimi",
            (date(2022, 12, 31),),
            None,
            None,
        ),
        (
            "01.05.2022 - 30.04.2023 özel hesap dönemine ilişkin yıllık finansal raporların",
            (date(2023, 4, 30),),
            None,
            None,
        ),
        ("31.03.2024 (9 Aylık) tarihli finansal raporların", (date(2024, 3, 31),), 3, None),
        ("30.04.2025 (Yıllık) tarihli finansal raporların", (date(2025, 4, 30),), 4, None),
        (
            "31.03.2026 tarihli (2025 9 aylık) finansal raporların",
            (date(2026, 3, 31),),
            3,
            2025,
        ),
        (
            "30.06.2026 ve 30.09.2026 tarihli finansal raporların",
            (date(2026, 6, 30), date(2026, 9, 30)),
            None,
            None,
        ),
    ],
)
def test_headers(header: str, ends: tuple[date, ...], term: int | None, year: int | None) -> None:
    period = parse_header(header)
    assert period is not None
    assert (period.ends, period.term, period.label_year) == (ends, term, year)


def test_a_header_without_a_period_is_none() -> None:
    assert parse_header("ek süre verilmesi uygun görülen şirketler") is None


def test_a_labelled_period_is_placed_on_the_companys_calendar() -> None:
    assert place_stated(date(2025, 12, 31), 2, None, 5) == date(2025, 11, 30)
    assert place_stated(date(2026, 3, 31), 3, 2025, 5) == date(2026, 2, 28)
    assert place_stated(date(2024, 3, 31), 3, None, 6) == date(2024, 3, 31)
    # a label far from the stated date: the stated date stays
    assert place_stated(date(2025, 12, 31), 2, None, 0) == date(2025, 12, 31)


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        (
            "Kavak Yapı Malzemeleri Sanayi ve Ticaret A.Ş.' ne",
            "Kavak Yapı Malzemeleri Sanayi ve Ticaret A.Ş.",
        ),
        ("Nar Tarım A.Ş. (12 Aylık Özel Hesap Dönemi) (", "Nar Tarım A.Ş."),
        ("ŞAFAKFOAM A.Ş.", "ŞAFAKFOAM A.Ş."),
    ],
)
def test_names_lose_kaps_leftovers(raw: str, cleaned: str) -> None:
    assert clean_name(raw) == cleaned


@pytest.mark.parametrize(
    ("notice", "title"),
    [
        ("Çınar Denim Tekstil San. ve Tic. A.Ş.", "ÇINAR DENİM TEKSTİL SANAYİ VE TİCARET A.Ş."),
        (
            "YAKA POLİETİLEN KÖPÜK SANAYİ VE TİCARET ANONİM ŞİRKETİ",
            "YAKA POLİETİLEN KÖPÜK SANAYİ VE TİCARET A.Ş.",
        ),
        ("Hisar Fabrikaları Türk A.Ş.", "HİSAR FABRİKALARI T.A.Ş."),
        ("Hisar Fabrikaları Türk T.A.Ş.", "HİSAR FABRİKALARI T.A.Ş."),
        ("OVASÖKE SÖKE ÇİMENTO SANAYİİ TÜRK A.Ş.", "OVASÖKE SÖKE ÇİMENTO SANAYİİ T.A.Ş."),
    ],
)
def test_the_notices_abbreviations_meet_the_company_list(notice: str, title: str) -> None:
    assert loose_key(name_key(notice)) == loose_key(name_key(title))


def test_different_companies_stay_apart() -> None:
    assert loose_key(name_key("Ovaçim Orta Ova Çimento Sanayii A.Ş.")) != loose_key(
        name_key("Ovasöke Söke Çimento Sanayii T.A.Ş.")
    )
