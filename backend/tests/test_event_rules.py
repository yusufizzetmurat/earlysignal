"""Event rules: KAP subjects, summaries and openings of the text to event types."""

import pytest

from app.services.event_radar import (
    EventTag,
    Party,
    classify,
    event_types,
    for_company,
    rules_version,
    unusual_months,
)

GENERAL = "Özel Durum Açıklaması (Genel)"
DEBT = "Pay Dışında Sermaye Piyasası Aracı İşlemlerine İlişkin Bildirim"
CANCELLED = "Hak Kullanım Süreç İptal Bildirimi"
EXCHANGE = "BISTECH Pay Piyasası Alım Satım Sistemi Duyurusu"
RATING = "Kredi Derecelendirmesi"


def types(subject: str, summary: str | None = None, text: str | None = None) -> set[str]:
    return {tag.type for tag in classify(subject, summary, text=text)}


@pytest.mark.parametrize(
    ("subject", "summary", "expected"),
    [
        (GENERAL, "Genel Müdürün Görevden Ayrılması", {"leadership_exit"}),
        (GENERAL, "Yönetim Kurulu Üyesinin İstifası Hakkında", {"leadership_exit"}),
        (GENERAL, "CEO Atanması Hakkında", {"leadership_change"}),
        (GENERAL, "Pay Alım Satım ve Devir Sözleşmesi İmzalanması", {"control_change"}),
        (GENERAL, "Örnek Gıda A.Ş. Paylarının Devralınması Hk.", {"control_change"}),
        ("Finansal Duran Varlık Edinimi", "Örnek Paylarının Satın Alınması", {"acquisition"}),
        ("Finansal Duran Varlık Satışı", "Bağlı Ortaklık Paylarının Satışı", {"asset_sale"}),
        ("Payların Geri Alınmasına İlişkin Bildirim", None, {"buyback"}),
        ("İzahname", "Sermaye Artırımına İlişkin İzahname Onayı", {"capital_raise"}),
        (CANCELLED, "Bedelli Sermaye Artırımı Süreç İptaline İlişkin Karar", {"capital_cancelled"}),
        (GENERAL, "Tahvilin kupon ödemesinin yapılamaması hk.", {"default"}),
        ("Temerrüt İşlemi", "Temerrüt İşleminin Tamamlanması", {"settlement_default"}),
        (GENERAL, "Banka Kredisi Yapılandırılması Hk.", {"restructuring"}),
        ("Ortaklık Aleyhine Dava Açılması", None, {"legal_proceeding"}),
        (GENERAL, "Grev Kararı Hakkında", {"labour_action"}),
        (RATING, "Uzun Vadeli Notun Düşürülmesi", {"rating_downgrade"}),
        ("Sermaye Piyasası Kurulu Tedbir Kararı", None, {"regulator_action"}),
        (EXCHANGE, "Pay Piyasasında Volatilite Bazlı Tedbir Sistemi", {"exchange_measure"}),
        ("Pay Bazında Devre Kesici Bildirimi", None, {"circuit_breaker"}),
        ("Pay Alım Satım Bildirimi", None, {"insider_trade"}),
        ("Finansal Rapor Ek Süre Taleplerine İlişkin SPK Değerlendirmesi", None, {"late_filing"}),
        ("Haber ve Söylentilere İlişkin Açıklama", "Haberler hk.", {"clarification"}),
        # one filing, two events
        (
            GENERAL,
            "Kayyım Atanması Süreci",
            {"regulator_action", "leadership_change"},
        ),
    ],
)
def test_events(subject: str, summary: str | None, expected: set[str]) -> None:
    assert types(subject, summary) == expected


@pytest.mark.parametrize(
    ("subject", "summary"),
    [
        (GENERAL, "Merkez Şube Açılışı Hk."),
        ("Finansal Rapor", None),
        ("BIST Pay Endeksleri", "Geri Alım Endeksi Değişiklikleri"),
        ("İşlem İptali", "VİOP İşlem İptali Duyuruları"),
        ("Genel Kurul İşlemlerine İlişkin Bildirim", "Olağan Genel Kurul Daveti"),
        # look-alikes: debt bought back or issued, a rating kept, a clause, a condition
        (GENERAL, "Finansman Bonosu Geri Alımı Hakkında"),
        ("İzahname", "Finansman Bonolarına İlişkin İzahname"),
        (GENERAL, "Bağlı Ortaklık Sermaye Artırımına Katılım"),
        (RATING, "Kredi Derecelendirme Notunun Teyidi"),
        (GENERAL, "Kredi sözleşmesindeki temerrüt hükümlerinin değiştirilmesi"),
        (DEBT, "Kupon ödemesinin yapılamaması halinde uygulanacak esaslar"),
        (GENERAL, "İştirakimizin tahvilinin kupon ödemesinin yapılamaması hk."),
        (GENERAL, "Yatırım Komitesi Yapılanması"),
        (GENERAL, "Kolaylaştırılmış Usulde Devralma Yoluyla Birleşme"),
        (GENERAL, "Tedbir Kararı Bulunmadığına İlişkin Açıklama"),
    ],
)
def test_routine_filings_and_look_alikes_are_not_events(subject: str, summary: str | None) -> None:
    assert types(subject, summary) == set()


@pytest.mark.parametrize(
    ("subject", "summary", "text", "expected"),
    [
        (
            GENERAL,
            "Kamuyu Bilgilendirme",
            "Genel Müdürümüz Deniz Örnek görevinden istifa etmiştir.",
            {"leadership_exit"},
        ),
        (
            DEBT,
            "Finansman Bonosu Hakkında",
            "Bononun kupon ödemesi yapılmış, anapara ödemesi yapılamamıştır.",
            {"default"},
        ),
        (
            GENERAL,
            "Haberler Hk.",
            "Tahvil kupon ödemesinin yapılamadığı iddiaları gerçeği yansıtmamaktadır.",
            {"clarification"},
        ),
        (
            EXCHANGE,
            "Pazar Duyurusu",
            "Örnek Sanayi A.Ş. payları Yakın İzleme Pazarı'na alınacaktır.",
            {"exchange_measure"},
        ),
        (
            EXCHANGE,
            "Pazar Duyurusu",
            "Örnek Sanayi A.Ş. payları Yakın İzleme Pazarı'ndan Ana Pazar'a alınmıştır.",
            set(),
        ),
        ("Finansal Rapor", None, "Sınırlı Olumlu Görüşün Dayanağı", {"audit_qualified"}),
        ("Finansal Rapor", None, "Görüşün Dayanağı", set()),
    ],
)
def test_events_told_only_in_the_text(
    subject: str, summary: str | None, text: str, expected: set[str]
) -> None:
    assert types(subject, summary, text) == expected


def test_a_report_kap_marked_late_is_an_event() -> None:
    assert {t.type for t in classify("Finansal Rapor", None, late=True)} == {"late_report"}


BUYER = Party("ALFAX", "ALFA GIDA SANAYİ A.Ş.")
TARGET = Party("BETAX", "BETA ÇİMENTO SANAYİ A.Ş.")
BANK = Party("GAMAX", "GAMA BANKASI A.Ş.")


def on_page(
    page: Party, filer: Party, summary: str, text: str | None = None, *, listed: bool = True
) -> list[EventTag]:
    return for_company(
        classify(GENERAL, summary, text=text),
        page,
        own=page is filer,
        filer_name=filer.name,
        filer_listed=listed,
        subject=GENERAL,
        summary=summary,
        text=text,
    )


def test_a_share_deal_is_an_acquisition_for_the_buyer_and_a_control_change_for_the_target() -> None:
    summary = "Beta Çimento Sanayi A.Ş. Paylarının Satın Alınması Hakkında"
    text = (
        "Şirketimiz tarafından Beta Çimento Sanayi A.Ş. sermayesinin %60'ını temsil eden "
        "payların satın alınmasına ilişkin pay alım satım sözleşmesi imzalanmıştır."
    )
    assert [t.type for t in on_page(BUYER, BUYER, summary, text)] == ["acquisition"]
    assert [t.type for t in on_page(TARGET, BUYER, summary, text)] == ["control_change"]


def test_a_loan_restructured_by_a_bank_is_the_borrowers_event() -> None:
    summary = "Liman kredisi yeniden yapılandırma işlemleri"
    assert on_page(BANK, BANK, summary) == []
    assert [t.type for t in on_page(BUYER, BUYER, summary)] == ["restructuring"]


def test_every_type_has_a_known_severity_and_the_version_is_a_hash_of_the_rules() -> None:
    assert {t.severity for t in event_types().values()} == {"high", "medium", "recurring"}
    assert rules_version().startswith("events-v1-")


def test_a_month_is_unusual_against_the_market() -> None:
    company = {"2026-05": 1, "2026-06": 4, "2026-07": 4, "2026-08": 5}
    market = {
        "2026-05": [0] * 18 + [1, 2],
        "2026-06": [0] * 19 + [1],
        "2026-07": [3, 4, 5, 6] * 5,  # a busy month for everyone
        "2026-08": [0, 1, 0],  # too few companies to say what is normal
    }
    result = unusual_months(company, market)
    assert set(result) == {"2026-06"}
    june = result["2026-06"]
    assert (june.count, june.market_typical, june.peer_count) == (4, 0, 20)
