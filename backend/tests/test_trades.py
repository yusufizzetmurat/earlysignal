"""Share trades of insiders and major holders, read from KAP's trade notices."""

from datetime import date

import pytest

from app.services.trades import parse_amount, parse_trade, trader_kind

FORM = (
    "09/11/2026 tarihinde DORUK İNŞAAT VE SANAYİ A.Ş. payları ile ilgili olarak 77,65 - 78,10 TL "
    "fiyat aralığından 100.000 TL toplam nominal tutarlı alış işlemi ve/veya 0 TL toplam nominal "
    "tutarlı satış işlemi tarafımca/ortaklığımızca gerçekleştirilmiştir. Bu işlemle birlikte DORUK "
    "İNŞAAT VE SANAYİ A.Ş. sermayesindeki paylarım/oy haklarım 09/11/2026 tarihi itibariyle "
    "%0,256 sınırına ulaşmıştır /aşmıştır. Ad Soyad / Ticaret Ünvanı : Deniz Ada Örnek"
)
HOLDER = (
    "31.08.2026 tarihinde Akçalı Tasarruf Finansman A.Ş. payları ile ilgili olarak ortalama "
    "65,032 TL fiyat ile 3.575.060,00 TL toplam nominal tutarlı alış işlemi ortaklığımızca "
    "gerçekleştirilmiştir. Bu işlemle birlikte Akçalı Tasarruf Finansman A.Ş. sermayesindeki "
    "paylarım/oy haklarım 31.08.2026 tarihi itibariyle % 28,90 sınırına ulaşmıştır. Ad Soyad / "
    "Ticaret Ünvanı : BOZKIR FİNANS HOLDİNG A.Ş. Adres : İstanbul"
)
FUND = (
    "16.02.2026 tarihi itibariyle 360,000.000 nominal pay alımı ve 12,920,869.000 nominal pay "
    "satımı gerçekleştirilmiş olup, yapılan işlemler sonucunda şirket sermayesi içindeki toplam "
    "pay oranı 5.533206%'dan 4.903853%'e düşmüştür."
)
FUND_SALE = (
    "27.11.2026 tarihinde KAVAK OTOMOBİL FABRİKASI A.Ş. B Grubu payları ile ilgili olarak "
    "252.29 fiyat ortalamasından 225.952 adet nominal tutarında satış işlemi Ekin Portföy "
    "Yönetimi A.Ş. olarak kurucusu bulunduğumuz yatırım fonu portföylerine Şirketimizce "
    "gerçekleştirilmiştir. Bu işlemle birlikte Kurucusu olduğumuz yatırım fonlarının toplu olarak "
    "KAVAK sermayesindeki B Grubu fiili dolaşımdaki paylarının/oy hakları 27.11.2026 tarihi "
    "itibariyle %2.89'dur."
)
RELAY = (
    "Sermaye Piyasası Kurulu'nun Seri: II, No:15.1 Sayılı Tebliği kapsamında Şükran Özge Örnek "
    "tarafından Kuruluşumuza gönderilen pay alım satım işlemlerine ilişkin açıklama ekte yer "
    "almaktadır."
)


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        ("100.000", 100000),
        ("3.575.060,00", 3575060),
        ("79,741.000", 79741),
        ("12,920,869.000", 12920869),
        ("225.952", 225952),
        ("0", 0),
    ],
)
def test_amounts_in_either_notation(raw: str, value: float) -> None:
    assert parse_amount(raw) == value


def test_the_standard_form() -> None:
    t = parse_trade(FORM, filer="KAMUYU AYDINLATMA PLATFORMU")
    assert t is not None
    assert (t.day, t.bought, t.sold, t.stake_after) == (date(2026, 11, 9), 100000, 0, 0.256)
    assert t.trader == "Deniz Ada Örnek"


def test_a_holder_raising_its_stake() -> None:
    t = parse_trade(HOLDER, filer="KAMUYU AYDINLATMA PLATFORMU")
    assert t is not None
    assert (t.bought, t.stake_after, t.trader) == (3575060, 28.90, "BOZKIR FİNANS HOLDİNG A.Ş.")


def test_a_fund_manager_report_with_before_and_after() -> None:
    t = parse_trade(FUND, filer="CEVİZ PORTFÖY YÖNETİMİ A.Ş.")
    assert t is not None
    assert (t.bought, t.sold, t.stake_before, t.stake_after) == (
        360000,
        12920869,
        5.533206,
        4.903853,
    )
    assert t.trader == "CEVİZ PORTFÖY YÖNETİMİ A.Ş." and t.kind == "institution"


def test_a_fund_sale() -> None:
    t = parse_trade(FUND_SALE, filer="EKİN PORTFÖY YÖNETİMİ A.Ş.")
    assert t is not None
    assert (t.sold, t.bought, t.stake_after) == (225952, 0, 2.89)


def test_a_relayed_notice_names_the_trader_even_before_its_attachment_is_read() -> None:
    t = parse_trade(RELAY, filer="KAMUYU AYDINLATMA PLATFORMU")
    assert t is not None and t.trader == "Şükran Özge Örnek" and t.bought is None


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("EKİN PORTFÖY YÖNETİMİ A.Ş.", "institution"),
        ("Example Bank Of Commerce Corporation", "institution"),
        ("Deniz Ada Örnek", "person_or_company"),
        ("BOZKIR FİNANS HOLDİNG A.Ş.", "person_or_company"),
    ],
)
def test_trader_kind(name: str, kind: str) -> None:
    assert trader_kind(name) == kind


def test_a_name_stops_at_the_next_form_label() -> None:
    text = HOLDER.replace(
        "BOZKIR FİNANS HOLDİNG A.Ş. Adres : İstanbul",
        "BOZKIR FİNANS HOLDİNG ANONİM ŞİRKETİ Tüzel Kişi Adına Bildirimi Yapan Gerçek Kişinin Adı Soyadı : X",
    )
    t = parse_trade(text, filer="KAP")
    assert t is not None and t.trader == "BOZKIR FİNANS HOLDİNG ANONİM ŞİRKETİ"


def test_a_company_relaying_another_partys_trade_is_not_the_trader() -> None:
    relay = RELAY.replace(
        "Şükran Özge Örnek tarafından Kuruluşumuza", "Gümüşdere Holding A.Ş. tarafından Şirketimize"
    )
    t = parse_trade(relay, filer="HİSAR POLYESTER SANAYİ A.Ş.")
    assert t is not None and t.trader == "Gümüşdere Holding A.Ş."
    body = "Toptan alış satış işlemi 1.000.000 nominal pay alımı ile gerçekleşmiştir."
    t = parse_trade(body, filer="BORSA İSTANBUL A.Ş.")
    assert t is not None and t.trader is None


def test_the_issuer_is_read_and_compared() -> None:
    from app.services.trades import same_company, trader_key

    t = parse_trade(FORM, filer="KAP")
    assert t is not None and t.issuer == "DORUK İNŞAAT VE SANAYİ A.Ş."
    assert same_company(t.issuer, "Doruk İnşaat ve Sanayi A.Ş.")
    assert not same_company(
        "ILGAZSA ILGAZ KAVAK TİCARET MERKEZİ A.Ş.", "HACI ÖMER KAVAK HOLDİNG A.Ş."
    )
    assert trader_key("ŞÜKRAN ÖZGE ÖRNEK") == trader_key("Şükran Özge Örnek")
    assert trader_key("Gümüşdere Holding A.Ş. (Gümüşdere)") == trader_key(
        "Gümüşdere Holding A.Ş. (Gümüşdere Holding)"
    )


@pytest.mark.parametrize(
    "name",
    [
        "The Example Brothers Group, Inc.",
        "E. Sample Group Inc.",
        "Example Management Company LLP",
    ],
)
def test_foreign_asset_managers_are_institutions(name: str) -> None:
    assert trader_kind(name) == "institution"


POOL = (
    "Bozkır Portföy Yönetimi A.Ş'nin kurucusu ve yöneticisi olduğu yatırım fonlarının "
    "portföylerinden Akçalı Tasarruf Finansman A.Ş. hisselerinde 01/12/2025 tarihinde "
    "(16,98 - 17,15) fiyat aralığından 19.300.000 toplam nominal tutarlı alış işlemi "
    "gerçekleşmiş. PAY ALIM / SATIM FORMU (16,98 - 17,15) fiyat aralığından 19.300.000 toplam "
    "nominal tutarlı alış işlemi gerçekleşmiş."
)


def test_a_fund_manager_naming_itself_with_the_form_twice() -> None:
    t = parse_trade(POOL, filer="BOZKIR PORTFÖY YÖNETİMİ A.Ş.")
    assert t is not None
    assert t.trader == "BOZKIR PORTFÖY YÖNETİMİ A.Ş." and t.kind == "institution"
    assert t.bought == 19300000  # not twice
    assert t.issuer == "Akçalı Tasarruf Finansman A.Ş."


def test_a_code_prefixed_issuer_is_the_company() -> None:
    from app.services.trades import same_company

    assert same_company(
        "LALEG / LALE GIDA SÜT ÜRÜNLERİ A.Ş.",
        "LALE GIDA SÜT ÜRÜNLERİ SANAYİ VE DIŞ TİCARET A.Ş.",
    )
