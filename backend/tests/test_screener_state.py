"""The screener's state questions: moves into Yakın İzleme Pazarı and measures in force."""

import pytest

from app.services.screener_state import yip_move

AKCAL = (
    "Akçalı Kablo Sanayi ve Ticaret A.Ş. (Şirket) paylarının, Kotasyon Yönergesi'nin (Yönerge) "
    "35/1-d maddesi kapsamında Yakın İzleme Pazarı'na alınmasına, aynı maddenin üçüncü fıkrası "
    "kapsamında Şirket paylarının işlem sırasının 09/09/2026 tarihinde kapatılmasına, "
    "10/09/2026 tarihinden itibaren Yakın İzleme Pazarı'nda yeniden işleme açılmasına karar "
    "verilmiştir."
)
BOZKR = (
    "Payları Yıldız Pazar'da işlem gören Bozkır Seramik Sanayi A.Ş.'nin (Şirket), konkordato "
    "talepli başvurusu sonucunda ilgili mahkeme tarafından geçici mühlet kararı verildiğine "
    "ilişkin 29/09/2026 tarihli özel durum açıklaması dikkate alınarak, Şirket paylarının, "
    "Kotasyon Yönergesi'nin (Yönerge) 35. maddesinin birinci fıkrasının (b) bendi kapsamında "
    "Yakın İzleme Pazarı'na alınmasına karar verilmiştir."
)
LIST = (
    "Payları Borsamız Ana Pazarı'nda işlem gören DORUK ALÜMİNYUM VE METAL SANAYİ "
    "VE TİCARET A.Ş. (DORUK.E), 01/12/2026 tarihinden itibaren (SALI) Yakın İzleme Pazarı'nda "
    "işlem görmeye başlayacaktır.\n"
    "Payları Borsamız Alt Pazarı'nda işlem gören EKİN PLASTİK AMBALAJ SANAYİ A.Ş. (EKINP.E), "
    "01/12/2026 tarihinden itibaren (SALI) Yakın İzleme Pazarı'nda işlem görmeye "
    "başlayacaktır."
)
TITLE = "Payların Yakın İzleme Pazarına Alınması"
OUT = (  # the same list, a company the other way: not a move into the market
    "Payları Borsamız Yakın İzleme Pazarı'nda işlem gören ÖRNEK SANAYİ A.Ş. (OUTCO.E), "
    "01/12/2026 tarihinden itibaren (SALI) Ana Pazar'da işlem görmeye başlayacaktır."
)
REOPENED = (
    "Örnek Sanayi A.Ş. (Şirket) paylarının işlem sırasının 10/09/2026 tarihinde Yakın İzleme "
    "Pazarı'nda yeniden işleme açılmasına karar verilmiştir."
)
NOT_NEEDED = "Örnek Sanayi A.Ş. paylarının Yakın İzleme Pazarı'na alınmasına gerek bulunmamıştır."
CONDITIONAL = (
    "Şirket paylarının, şartların oluşması halinde Yakın İzleme Pazarı'na alınmasına karar "
    "verilmiştir."
)


@pytest.mark.parametrize(
    ("ticker", "summary", "text", "expected"),
    [
        ("AKCAL", TITLE, AKCAL, True),  # "alınmasına, ... karar verilmiştir"
        ("BOZKR", TITLE, BOZKR, True),  # "talepli" before the market's name is no negative
        ("DORUK", "Pazar Değişikliği", LIST, True),  # a line of the exchange's list
        ("EKINP", "Pazar Değişikliği", LIST, True),
        ("CEVIZ", "Pazar Değişikliği", LIST, False),  # not on the list: no line is its own
        ("OUTCO", "Pazar Değişikliği", OUT, False),  # the other way: out of the market
        ("OUTCO", "Pazar Değişikliği", LIST + "\n" + OUT, False),
        ("ORNEK", TITLE, REOPENED, False),  # reopened in the market: not a move into it
        ("ORNEK", TITLE, NOT_NEEDED, False),  # the text says it is not needed
        ("ORNEK", TITLE, CONDITIONAL, False),  # a conditional is no statement
        ("AKCAL", TITLE, "Şirketimiz bu konuda kamuoyunu bilgilendirmektedir.", False),
        ("AKCAL", TITLE, "  ", True),  # a blank text is no text: the title says it
        ("AKCAL", TITLE, None, True),  # no text: KAP's own title for one company's move
        ("AKCAL", "Payların Yakın İzleme Pazarı'na Alınması", None, True),
        ("AKCAL", "Pay Piyasasında Volatilite Bazlı Tedbir Sistemi", None, False),
        ("AKCAL", "Pay Sırasının İşleme Kapatılması", None, False),
        ("AKCAL", "Pay Sırasının İşleme Açılması", None, False),
        ("AKCAL", "İşlem İptali", None, False),
        ("AKCAL", "Pazar Değişikliği", None, None),  # could be a move: no text, no verdict
        ("AKCAL", None, None, None),
    ],
)
def test_the_move_into_the_market_is_read_from_the_words(
    ticker: str, summary: str | None, text: str | None, expected: bool | None
) -> None:
    assert yip_move(ticker, summary, text) is expected


def test_a_typographic_apostrophe_reads_like_the_plain_one() -> None:
    assert yip_move("DORUK", "Pazar Değişikliği", LIST.replace("'", "’")) is True
