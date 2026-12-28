from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

import pytest

from app.services.event_files import (
    FileItem,
    cited_dates,
    files_version,
    group_files,
    party_keys,
    primary_family,
)
from app.services.event_radar import Party

COMPANY = Party("ALFA", "ALFA ÖRNEK SANAYİ VE TİCARET A.Ş.")
T0 = datetime(2026, 3, 2, 9, 0, tzinfo=UTC)
GENEL = "Özel Durum Açıklaması (Genel)"


def item(
    n: int,
    day: float,
    types: tuple[str, ...],
    *,
    summary: str = "",
    text: str = "",
    own: bool = True,
    filer: str = COMPANY.name,
    relevance: str | None = "own",
    subject: str = GENEL,
    period: tuple[int, str] | None = None,
) -> FileItem:
    return FileItem(
        key=f"d{n}",
        index=1_000 + n,
        published_at=T0 + timedelta(days=day),
        types=types,
        relevance=relevance if own or relevance != "own" else "about",
        own=own,
        filer_name=filer,
        subject=subject,
        summary=summary,
        text=text,
        report_year=period[0] if period else None,
        report_term=period[1] if period else None,
    )


def files_of(items: list[FileItem]) -> list[list[str]]:
    return [[str(k) for k in f.items] for f in group_files(COMPANY, items)]


def test_party_keys_ignore_legal_forms_fillers_and_spellings() -> None:
    a = party_keys("Örnek Turizm ve Ticaret A.Ş.'nin paylarının devralınması", COMPANY)
    b = party_keys("Örnek Turizm ve Tic. A.Ş.nin paylarının satın alınması", COMPANY)
    assert a == b == {"ornek turizm"}


def test_party_keys_leave_out_the_company_itself_in_any_spacing() -> None:
    company = Party("AKCL", "AKÇALI TASARRUF FİNANSMAN A.Ş.")
    text = (
        "Bozkır Finans Holding A.Ş. ile Akça Lı Tasarruf Finansman A.Ş. ve "
        "Şirketimiz Akçalı Tasarruf Finansman A.Ş. payları"
    )
    assert party_keys(text, company) == {"bozkir finans holding"}


def test_party_keys_leave_out_authorities_and_generic_names() -> None:
    text = (
        "Rekabet Kurumu ve Sermaye Piyasası Kurulu onayı ile Borsa İstanbul A.Ş. nezdinde; "
        "Katılım Bankası satın alımı. Beta Çimento A.Ş. payları"
    )
    assert party_keys(text, COMPANY) == {"beta cimento"}


def test_party_keys_split_a_list_of_companies() -> None:
    text = (
        "Gama Tasarruf Finansman A.Ş, Delta Gıda A.Ş. ve Epsilon Katılım Bankası A.Ş.'nin payları"
    )
    assert party_keys(text, COMPANY) == {
        "gama tasarruf finansman",
        "delta gida",
        "epsilon katilim bankasi",
    }


def test_party_keys_take_a_group_as_its_own_name() -> None:
    assert party_keys("Beta Grubu şirketleri tarafından devralınması", COMPANY) == {"beta grubu"}


def test_a_parent_named_as_such_on_the_own_filing_is_the_companys_side() -> None:
    text = "grup çatı şirketimiz Omega Finans Holding A.Ş. tarafından Zeta Menkul A.Ş. alımı"
    assert party_keys(text, COMPANY, own=True) == {"zeta menkul"}
    assert party_keys(text, COMPANY, own=False) == {"omega finans holding", "zeta menkul"}


def test_a_citation_needs_a_disclosure_word_as_a_whole_word() -> None:
    """A date of a decision, a meeting, a contract or a report cites no disclosure, nor does a word
    that merely starts like one ("kapasite")."""
    assert (
        cited_dates("01.03.2026 tarihli Yönetim Kurulu kararı kapsamında tahsisli sermaye artırımı")
        == set()
    )
    assert cited_dates("05.03.2026 tarihinde kapasite artışı için yatırım açıklanmıştır") == set()
    assert cited_dates("12.02.2026 tarihli pay alım sözleşmesi ve açıklamalar") == set()
    assert cited_dates("2025 yılına ait 15.03.2026 tarihli faaliyet raporu") == set()
    assert cited_dates(
        "Bankamız tarafından 17.09.2026 tarihinde yapılan Özel Durum Açıklamasını"
    ) == {"2026-09-17"}


def test_cited_dates_numeric_word_and_lists() -> None:
    assert cited_dates("09.09.2026 tarihinde yapılan özel durum açıklamasında") == {"2026-09-09"}
    assert cited_dates("daha önce 17.09.2026 ve 25.09.2026 tarihlerinde yapılan Açıklamaları") == {
        "2026-09-17",
        "2026-09-25",
    }
    assert cited_dates("31 Temmuz 2026 tarihli açıklamamızda") == {"2026-07-31"}
    assert cited_dates("İlgi: 19/11/2025 tarihli KAP açıklamamız") == {"2025-11-19"}
    # a date that does not cite a disclosure
    assert cited_dates("30.09.2026 tarihinde Rekabet Kurumu nezdinde başvuru yapılmıştır") == set()
    assert cited_dates("02.07.2021-18.08.2022 tarihleri arasında geri alım") == set()


DEAL = ("control_change",)


def test_a_development_by_name_across_filers() -> None:
    items = [
        item(1, 0, DEAL, summary="Şirketimiz Paylarının Devrine İlişkin Görüşmeler",
             text="Beta Holding A.Ş. tarafından payların devralınmasına yönelik görüşmeler"),
        item(2, 2, DEAL, own=False, filer="BETA HOLDİNG A.Ş.",
             summary="Alfa Örnek Sanayi A.Ş. Paylarının Devralınması",
             text="Beta Holding A.Ş. ile pay devir sözleşmesi imzalanmıştır."),
    ]  # fmt: skip
    assert files_of(items) == [["d1", "d2"]]
    assert group_files(COMPANY, items)[0].reasons == ["anchor", "party"]


def test_a_reference_by_date_joins_the_cited_file() -> None:
    items = [
        item(1, 0, DEAL, summary="Pay devri görüşmeleri"),
        item(2, 4, DEAL, summary="Pay Devir Sürecine İlişkin Gelişmeler",
             text=f"Şirketimiz tarafından {T0:%d.%m.%Y} tarihinde yapılan özel durum açıklamasında"),
    ]  # fmt: skip
    files = group_files(COMPANY, items)
    assert [f.items for f in files] == [["d1", "d2"]]
    assert files[0].reasons[1] == "reference"


def test_an_undated_continuation_of_the_same_filer() -> None:
    other = "GAMA KATILIM BANKASI A.Ş."
    items = [
        item(1, 0, DEAL, own=False, filer=other, summary="Satın alma süreci",
             text="Bankamız tarafından süreç başlatılmıştır."),
        item(2, 10, DEAL, own=False, filer=other, summary="Süreç hakkında",
             text="Bankamızın daha önce yayımlanan özel durum açıklamaları ile bilgi verilmiştir."),
    ]  # fmt: skip
    assert files_of(items) == [["d1", "d2"]]


def test_a_change_of_counterparty_starts_a_new_file_linked_to_the_earlier() -> None:
    items = [
        item(1, 0, DEAL, text="Beta Grubu şirketleri tarafından devralınmasına yönelik görüşmeler"),
        item(2, 3, DEAL, own=False, filer="BETA YATIRIM A.Ş.",
             text="Beta Grubu'nun Alfa Örnek payları devralma süreci"),
        item(3, 8, DEAL, text="Gama Katılım Bankası A.Ş. tarafından satın alma görüşmeleri"),
    ]  # fmt: skip
    files = group_files(COMPANY, items)
    assert [f.items for f in files] == [["d1", "d2"], ["d3"]]
    assert files[1].previous == "d1"  # the earlier file, by its first disclosure


def test_unrelated_deals_on_one_day_stay_apart() -> None:
    items = [
        item(1, 0, ("group_deal",), text="grup çatı şirketimiz Omega Finans Holding A.Ş. "
             "tarafından Zeta Menkul Değerler A.Ş. payları alınmıştır"),
        item(2, 0, ("group_deal",), text="grup çatı şirketimiz Omega Finans Holding A.Ş. "
             "tarafından Kappa Gıda A.Ş. payları alınmıştır"),
    ]  # fmt: skip
    assert files_of(items) == [["d1"], ["d2"]]


def test_a_buyback_and_a_deal_are_different_subjects() -> None:
    items = [
        item(1, 0, ("buyback",), text="Beta Holding A.Ş.'nin pay alım kararı"),
        item(2, 5, DEAL, text="Beta Holding A.Ş. tarafından devralma"),
    ]
    assert files_of(items) == [["d1"], ["d2"]]


def test_the_window_is_thirty_days_from_the_latest_item() -> None:
    text = "Beta Çimento A.Ş. payları"
    items = [
        item(1, 0, DEAL, text=text),
        item(2, 20, DEAL, text=text),
        item(3, 50, DEAL, text=text),  # 30 days after the latest: joins
        item(4, 80 + 1 / 86_400, DEAL, text=text),  # a second past 30 days: a new file
    ]
    files = group_files(COMPANY, items)
    assert [f.items for f in files] == [["d1", "d2", "d3"], ["d4"]]
    assert files[1].previous == "d1"


def test_board_changes_of_the_company_are_one_development() -> None:
    items = [
        item(1, 0, ("leadership_exit",), summary="Bağımsız Yönetim Kurulu Üyesi İstifası"),
        item(2, 12, ("leadership_exit",), summary="Yönetim Kurulu Üyesi İstifası"),
        item(3, 20, ("leadership_change",), summary="Genel Müdür Ataması"),
        # another company's board, in a filing by another company: not this company's board
        item(4, 21, ("leadership_exit",), own=False, filer="BETA YATIRIM A.Ş.",
             summary="Omega Holding A.Ş. Yönetim Kurulu Üyelerinin Ayrılması"),
    ]  # fmt: skip
    assert files_of(items) == [["d1", "d2", "d3"], ["d4"]]


def test_successive_measures_on_the_share_are_one_development() -> None:
    bist = "BORSA İSTANBUL A.Ş."
    items = [
        item(1, 0, ("exchange_measure",), own=False, filer=bist, relevance="about",
             summary="Pay Piyasasında Volatilite Bazlı Tedbir Sistemi"),
        item(2, 9, ("regulator_action",), own=False, filer="KAMUYU AYDINLATMA PLATFORMU",
             relevance="about", summary="Sermaye Piyasası Kurulu Tedbir Kararı"),
        item(3, 12, ("unusual_trading",), summary="Olağan Dışı Fiyat ve Miktar Hareketleri"),
        item(4, 60, ("exchange_measure",), own=False, filer=bist, relevance="about"),
    ]  # fmt: skip
    files = group_files(COMPANY, items)
    assert [f.items for f in files] == [["d1", "d2", "d3"], ["d4"]]
    assert files[1].previous is None  # a subject alone links nothing


def test_a_lift_and_a_reopening_are_steps_of_the_measure_s_development() -> None:
    from app.services.event_radar import classify

    bist = "BORSA İSTANBUL A.Ş."
    measure = (GENEL, "Şirketimize denetim kayyımı görevlendirilmesi hakkında")
    lift = (GENEL, "Denetim kayyımlığı tedbirinin kaldırılması hakkında")
    halt = ("Pay İşlem Sırası Kapatma / Açma", "Pay Sırasının İşleme Kapatılması")
    reopening = ("Pay İşlem Sırası Kapatma / Açma", "Pay Sırasının İşleme Açılması")
    for subject, summary in (measure, lift):
        assert {t.type for t in classify(subject, summary)} == {"regulator_action"}
    for subject, summary in (halt, reopening):
        assert {t.type for t in classify(subject, summary)} == {"exchange_measure"}
    items = [
        item(1, 0, ("regulator_action",), summary=measure[1]),
        item(2, 20, ("regulator_action",), summary=lift[1]),
    ]
    assert files_of(items) == [["d1", "d2"]]
    items = [
        item(1, 0, ("exchange_measure",), own=False, filer=bist, relevance="about",
             subject=halt[0], summary=halt[1]),
        item(2, 1, ("exchange_measure",), own=False, filer=bist, relevance="about",
             subject=reopening[0], summary=reopening[1]),
    ]  # fmt: skip
    assert files_of(items) == [["d1", "d2"]]


def test_a_called_off_deal_joins_the_process_it_ends() -> None:
    """A called-off deal of another kind is kept with its process by kind, as a cancelled raise
    is."""
    items = [
        item(1, 0, ("capital_raise",), summary="Bedelli Sermaye Artırımı Kararı"),
        item(2, 3, ("deal_cancelled",), summary="Bedelli Sermaye Artırımı Sürecinin İptali"),
    ]
    assert files_of(items) == [["d1", "d2"]]


def test_a_capital_process_by_kind() -> None:
    raise_ = ("capital_raise",)
    items = [
        item(1, 0, raise_, summary="Bedelsiz Sermaye Artırımına İlişkin SPK Başvurusu"),
        item(2, 3, raise_, summary="Bedelli Sermaye Artırımı Kararı"),
        item(3, 10, raise_, summary="Bedelsiz Sermaye Artırımına İlişkin SPK Onayı"),
        item(4, 12, ("capital_cancelled",), summary="Bedelli Sermaye Artırımı Sürecinin İptali"),
        item(5, 14, raise_, summary="Sermaye Artırımı Hakkında"),  # no kind: on its own
    ]
    assert files_of(items) == [["d1", "d3"], ["d2", "d4"], ["d5"]]


def test_one_report_periods_filing_problems() -> None:
    items = [
        item(1, 0, ("late_filing",), period=(2026, "Q2")),
        item(2, 6, ("late_report",), period=(2026, "Q2")),
        item(3, 8, ("late_report",), period=(2026, "Q1")),
        item(4, 9, ("legal_proceeding",), summary="Dava hakkında"),
    ]
    assert files_of(items) == [["d1", "d2"], ["d3"], ["d4"]]


def test_one_family_per_file() -> None:
    items = [
        item(1, 0, DEAL, text="Beta Çimento A.Ş. payları"),
        item(2, 1, ("leadership_exit",), text="Beta Çimento A.Ş. payları"),
        # a deal that also reports board changes goes with its most serious event: the deal
        item(3, 2, ("control_change", "leadership_change"), text="Beta Çimento A.Ş. payları"),
    ]
    files = group_files(COMPANY, items)
    assert [(f.family, f.items) for f in files] == [
        ("ownership", ["d1", "d3"]),
        ("leadership", ["d2"]),
    ]


def test_recurring_notices_by_company_type_and_month() -> None:
    breaker, trade = ("circuit_breaker",), ("insider_trade",)
    month_end = datetime(2026, 3, 31, 20, 59, tzinfo=UTC)  # 23:59 in Istanbul
    items = [
        item(1, 0, breaker, relevance="routine", own=False, filer="BORSA İSTANBUL A.Ş."),
        item(2, 5, trade, relevance="about", own=False, filer="KAP"),
        item(3, 9, breaker, relevance="routine", own=False, filer="BORSA İSTANBUL A.Ş."),
        FileItem("d4", 2_000, month_end, breaker, "routine", False, "BIST", None, None, ""),
        FileItem(
            "d5", 2_001, month_end + timedelta(minutes=2), breaker, "routine", False, "BIST",
            None, None, "",
        ),
    ]  # fmt: skip
    files = group_files(COMPANY, items)
    assert [(f.recurring_type, f.month, f.items) for f in files] == [
        ("circuit_breaker", "2026-03", ["d1", "d3", "d4"]),
        ("insider_trade", "2026-03", ["d2"]),
        ("circuit_breaker", "2026-04", ["d5"]),
    ]
    assert all(f.previous is None for f in files)


def test_lists_and_untagged_links_get_no_file() -> None:
    items = [
        item(1, 0, ("leadership_exit",), relevance="listed", own=False, filer="KAP"),
        item(2, 1, ()),
        item(3, 2, ("control_change",), relevance="routine", own=False, filer="BIST"),
    ]
    assert files_of(items) == []


def test_primary_family() -> None:
    assert primary_family(["leadership_change", "control_change"]) == "ownership"
    assert primary_family(["circuit_breaker"]) is None
    assert primary_family([]) is None


POOL = [
    ("control_change", "Beta Çimento A.Ş. payları"),
    ("control_change", "Gama Gıda A.Ş. payları"),
    ("acquisition", "Beta Çimento A.Ş. payları"),
    ("leadership_exit", ""),
    ("exchange_measure", ""),
    ("capital_raise", "Bedelli sermaye artırımı"),
    ("circuit_breaker", ""),
    ("legal_proceeding", ""),
]


def _random_items(rng: random.Random, n: int) -> list[FileItem]:
    out: list[FileItem] = []
    day = 0.0
    for i in range(n):
        day += rng.choice([0, 0.5, 3, 12, 29, 31, 45])
        t, text = rng.choice(POOL)
        if rng.random() < 0.2 and out:
            text += f" {out[rng.randrange(len(out))].published_at:%d.%m.%Y} tarihli açıklamamız"
        out.append(item(i, day, (t,), text=text, summary=text))
    return out


@pytest.mark.parametrize("seed", range(25))
def test_files_of_a_prefix_are_the_files_of_all_cut_there(seed: int) -> None:
    rng = random.Random(seed)
    items = _random_items(rng, rng.randint(5, 40))
    full = group_files(COMPANY, items)
    cut = rng.randrange(len(items))
    seen = {i.key for i in items[:cut]}
    restricted = [
        (f.anchor, f.family, f.previous, [k for k in f.items if k in seen])
        for f in full
        if f.anchor in seen
    ]
    prefix = [(f.anchor, f.family, f.previous, f.items) for f in group_files(COMPANY, items[:cut])]
    assert prefix == restricted


@pytest.mark.parametrize("seed", range(10))
def test_input_order_does_not_matter_and_each_item_is_in_one_file(seed: int) -> None:
    rng = random.Random(seed)
    items = _random_items(rng, 30)
    shuffled = items[:]
    rng.shuffle(shuffled)
    a, b = group_files(COMPANY, items), group_files(COMPANY, shuffled)
    assert [(f.anchor, f.items, f.previous) for f in a] == [
        (f.anchor, f.items, f.previous) for f in b
    ]
    keys = [k for f in a for k in f.items]
    assert len(keys) == len(set(keys))
    assert all(f.items[0] == f.anchor for f in a)


def test_the_files_version_carries_the_rules_version() -> None:
    from app.services.event_radar import rules_version

    assert files_version().startswith("files-")
    assert files_version().endswith(rules_version())


def test_a_row_without_text_joins_by_its_summary() -> None:
    """History rows stored from KAP's list alone have no text: their summary and subject are enough,
    and they are filed like any other row."""
    items = [
        item(1, 0, DEAL, summary="Beta Çimento A.Ş. Paylarının Satın Alınması",
             text="Beta Çimento A.Ş. ile pay devir sözleşmesi imzalanmıştır."),
        item(2, 6, DEAL, summary="Beta Çimento A.Ş. Paylarının Devrinin Tamamlanması", text=""),
        item(3, 9, ("leadership_exit",), summary="Yönetim Kurulu Üyesi İstifası", text=""),
        item(4, 12, ("leadership_exit",), summary="Genel Müdür İstifası", text=""),
    ]  # fmt: skip
    assert files_of(items) == [["d1", "d2"], ["d3", "d4"]]


def test_a_continuation_needs_a_shared_name_or_subject() -> None:
    """On the company's own page the filer is always the company: "daha önce yapılan
    açıklamalarımız" alone ties nothing."""
    raise_ = ("capital_raise",)
    later = "Daha önce yapılan açıklamalarımızda belirtildiği üzere süreç devam etmektedir."
    items = [
        item(1, 0, raise_, summary="Bedelsiz Sermaye Artırımına İlişkin SPK Başvurusu"),
        item(2, 9, raise_, summary="Borçlanma Aracı İhracı Hakkında", text=later),
        item(3, 12, ("legal_proceeding",), summary="Dava hakkında"),
        item(4, 15, ("legal_proceeding",), summary="Dava süreci", text=later),
    ]
    assert files_of(items) == [["d1"], ["d2"], ["d3"], ["d4"]]


def test_conflicting_kinds_are_not_joined_by_a_shared_name() -> None:
    broker = "Gama Yatırım Menkul Değerler A.Ş. aracılığıyla satış yapılacaktır."
    raise_ = ("capital_raise",)
    items = [
        item(1, 0, raise_, summary="Bedelli Sermaye Artırımı", text=broker),
        item(2, 4, raise_, summary="Borçlanma Aracı İhracı", text=broker),
    ]
    assert files_of(items) == [["d1"], ["d2"]]


def test_intermediaries_are_not_parties() -> None:
    """A broker, an auditor, a valuation firm or a rating agency named in its role ties no two
    developments together."""
    text = (
        "İşlem Delta Yatırım Menkul Değerler A.Ş. aracılığıyla gerçekleştirilmiştir. "
        "Değerleme raporu Epsilon Gayrimenkul Değerleme A.Ş. tarafından hazırlanmıştır. "
        "Bağımsız denetim kuruluşu Zeta Bağımsız Denetim A.Ş. ve aracı kurum Eta Menkul "
        "Değerler A.Ş. olarak belirlenmiştir. Theta Kredi Derecelendirme A.Ş. notu teyit etti."
    )
    assert party_keys(text, COMPANY) == set()
    items = [
        item(1, 0, ("acquisition",), text=text),
        item(2, 3, ("acquisition",), text=text),
    ]
    assert files_of(items) == [["d1"], ["d2"]]


def test_a_citation_does_not_override_another_deal() -> None:
    """A filing about one company citing a filing about another, the same week: the summaries name
    different companies, so the citation does not decide."""
    items = [
        item(1, 0, ("acquisition",), summary="Beta Turizm A.Ş. Paylarının Devralınması",
             text="Beta Turizm A.Ş. payları"),
        item(2, 3, ("acquisition",), summary="Gama Turizm A.Ş.'nin Kuruluşu",
             text=f"{T0:%d.%m.%Y} tarihli özel durum açıklamamızda belirtilen Gama Turizm A.Ş."),
    ]  # fmt: skip
    assert files_of(items) == [["d1"], ["d2"]]


def test_a_citation_of_a_day_with_two_open_files_does_not_decide() -> None:
    day = f"{T0:%d.%m.%Y} tarihli özel durum açıklamamız"
    items = [
        item(1, 0, ("acquisition",), summary="Beta Gıda A.Ş. Paylarının Alımı",
             text="Beta Gıda A.Ş. payları"),
        item(2, 0, ("acquisition",), summary="Gama Kimya A.Ş. Paylarının Alımı",
             text="Gama Kimya A.Ş. payları"),
        # names Gama: joins Gama's file by name; the citation alone could be either
        item(3, 5, ("acquisition",), text=f"{day} ile duyurulan Gama Kimya A.Ş. işlemi"),
        # names neither: stays apart
        item(4, 6, ("acquisition",), text=f"{day} kapsamındaki işlem tamamlanmıştır."),
    ]  # fmt: skip
    assert files_of(items) == [["d1"], ["d2", "d3"], ["d4"]]


def test_a_previous_development_needs_a_shared_name() -> None:
    """Board departures 40 days apart: two developments, not linked (a subject alone links nothing);
    a deal's step after a quiet month is linked by the company it names."""
    items = [
        item(1, 0, ("leadership_exit",), summary="Yönetim Kurulu Üyesi İstifası"),
        item(2, 40, ("leadership_exit",), summary="Genel Müdür İstifası"),
        item(3, 0, DEAL, text="Beta Çimento A.Ş. payları"),
        item(4, 45, DEAL, text="Beta Çimento A.Ş. payları"),
    ]
    files = {f.anchor: f for f in group_files(COMPANY, items)}
    assert files["d2"].previous is None
    assert files["d4"].previous == "d3"
