"""How a disclosure relates to a company: its own filing, about it, a list it is in, routine."""

import pytest

from app.services.event_radar import Party
from app.services.relevance import classify_relevance, link_relevance, related_codes

GENEL = "Özel Durum Açıklaması (Genel)"


# (subject, summary, own filing, related stocks, filed by a listed company, expected)
CASES = [
    (GENEL, "Genel Müdür İstifası Hakkında", True, 1, True, "own"),
    (GENEL, "Merkez Şube Açılışı Hk.", True, 1, True, "routine"),  # own, but routine
    (GENEL, "Mart 2026 Aylık Gerçekleşen Sözleşme Büyüklüğü", True, 1, True, "routine"),
    ("Pay Bazında Devre Kesici Bildirimi", None, False, 1, False, "routine"),
    ("BIST Pay Endeksleri", "Endeks değişikliği", False, 1, False, "routine"),
    ("Hak Kullanımı", "Hak Kullanımı", False, 1, False, "routine"),
    ("Pay Mali Hak Kullanım İşlemi - Nakit Ödeme", None, False, 1, False, "routine"),
    ("Şirket Genel Bilgi Formu", None, True, 1, True, "routine"),
    ("SPK İşlem Yasağı Nedeniyle Pay Duyurusu", None, False, 35, False, "listed"),
    (
        "Kamuyu Aydınlatma Platformu Duyurusu",
        "Yatırım Fonlarına İlişkin Rehberin 9.8.",
        False,
        12,
        False,
        "listed",
    ),
    (GENEL, "Bozkır Finans Holding A.Ş. Paylarının Devralınma Süreci", False, 3, True, "about"),
    # an acquirer's filing about a group deal names every group company: about each of them
    (GENEL, "Bozkır Finans Holding A.Ş. Paylarının Devralınma Süreci", False, 10, True, "about"),
    ("Sermaye Piyasası Kurulu Tedbir Kararı", None, False, 2, False, "about"),
    ("Temerrüt İşlemi", "Temerrüt İşleminin Tamamlanması", False, 1, False, "about"),
    # an exchange measure naming five stocks is a measure on each of them
    ("Borsa Duyurusu", "Pay Piyasasında Volatilite Bazlı Tedbir Sistemi", False, 5, False, "about"),
]


@pytest.mark.parametrize(("subject", "summary", "own", "related", "by_company", "expected"), CASES)
def test_relevance(
    subject: str, summary: str | None, own: bool, related: int, by_company: bool, expected: str
) -> None:
    result = classify_relevance(
        subject, summary, own=own, related_count=related, filed_by_company=by_company
    )
    assert result == expected


SPK_MEASURE = "Sermaye Piyasası Kurulu Tedbir Kararı"
ON_BETA_MARKET = (
    "a) Beta Gıda Sanayi ve Ticaret A.Ş. (BETAG) pay piyasasında gerçekleştirilen işlemlerde "
    "sorumluluğu bulunan aşağıdaki kişiler hakkında, Gama Seramik A.Ş. (GAMAS) ve Delta "
    "Tekstil A.Ş. (DELTA) paylarında da işlem yasağı getirilmiştir."
)


@pytest.mark.parametrize(
    ("company", "expected"),
    [
        (Party("BETAG", "BETA GIDA SANAYİ VE TİCARET A.Ş."), "about"),  # its own market
        (Party("GAMAS", "GAMA SERAMİK A.Ş."), "listed"),  # named, acted on another (C1)
        (Party("DELTA", "DELTA TEKSTİL A.Ş."), "listed"),
    ],
)
def test_an_spk_measure_is_about_the_company_whose_market_it_names(
    company: Party, expected: str
) -> None:
    assert (
        link_relevance(
            SPK_MEASURE,
            SPK_MEASURE,
            ON_BETA_MARKET,
            company=company,
            own=False,
            filer_listed=False,
            codes=[],
            links=3,
        )
        == expected
    )


def test_a_move_into_the_watch_market_acts_on_each_company_it_names() -> None:
    result = classify_relevance(
        "Borsa Duyurusu",
        "Payların Yakın İzleme Pazarına Alınması",
        own=False,
        related_count=5,
        filed_by_company=False,
    )
    assert result == "about"


def test_a_move_out_of_the_watch_market_does_not_act_on_each_company() -> None:
    for summary in (
        "Payların Yakın İzleme Pazarından Ana Pazara Aktarılması",
        "Yakın İzleme Pazarına Alınma Kriterleri Hakkında",
    ):
        result = classify_relevance(
            "Borsa Duyurusu", summary, own=False, related_count=5, filed_by_company=False
        )
        assert result == "listed", summary


def test_related_codes_are_parsed_and_deduplicated() -> None:
    assert related_codes("AKCAL, ORNEK,TRA ,AKCAL") == ["AKCAL", "ORNEK", "TRA"]
    assert related_codes(None) == [] and related_codes("") == []


@pytest.mark.parametrize(
    ("subject", "summary", "text", "expected"),
    [
        ("Kar Payı Dağıtım İşlemlerine İlişkin Bildirim", None, "", "routine"),
        ("Borsa İstanbul A.Ş. Duyurusu", "Yatırımcı Bazında Tedbir Uygulanması", "", "routine"),
        (
            "Sermaye Piyasası Kurulu Tedbir Kararı",
            None,
            "a) X AŞ (XXXX) pay piyasasında gerçekleştirilen işlemlerde sorumluluğu bulunan kişiler",
            "listed",
        ),
    ],
)
def test_routine_and_listed_notices(
    subject: str, summary: str | None, text: str, expected: str
) -> None:
    own = subject.startswith("Kar Payı")
    got = classify_relevance(
        subject, summary, own=own, related_count=1, filed_by_company=own, text=text
    )
    assert got == expected
