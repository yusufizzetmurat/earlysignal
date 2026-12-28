import pytest

from app.services.text_hygiene import normalise_text, split_sentences, turkish_lower


def test_turkish_lower_handles_dotted_and_dotless_i() -> None:
    assert turkish_lower("İSTANBUL IĞDIR") == "istanbul ığdır"
    assert turkish_lower("AKÇALI TASARRUF") == "akçalı tasarruf"
    # str.lower() gets this wrong: "İ".lower() is "i̇" (i + combining dot)
    assert "İ".lower() != turkish_lower("İ")


def test_normalise_text_cleans_invisible_characters_and_whitespace() -> None:
    raw = "Şirke­timiz​  açıkladı.\xa0\r\n\r\n\r\nYeni\tparagraf  "
    assert normalise_text(raw) == "Şirketimiz açıkladı.\n\nYeni paragraf"


def test_normalise_text_composes_decomposed_letters() -> None:
    decomposed = "Şirket"  # S + combining cedilla
    assert normalise_text(decomposed) == "Şirket"


def test_normalise_text_empty() -> None:
    assert normalise_text("") == ""
    assert normalise_text(" \n​ ") == ""


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Şirketimiz zarar açıkladı. Yönetim kurulu toplandı.",
            ["Şirketimiz zarar açıkladı.", "Yönetim kurulu toplandı."],
        ),
        (
            "Akçalı Tasarruf Finansman A.Ş. paylarının devri görüşülmektedir. Süreç devam ediyor.",
            [
                "Akçalı Tasarruf Finansman A.Ş. paylarının devri görüşülmektedir.",
                "Süreç devam ediyor.",
            ],
        ),
        (
            "Sermaye 7.500.000.000 TL'den 20.000.000.000 TL'ye çıkarıldı. Karar 20.01.2026 tarihlidir.",
            [
                "Sermaye 7.500.000.000 TL'den 20.000.000.000 TL'ye çıkarıldı.",
                "Karar 20.01.2026 tarihlidir.",
            ],
        ),
        (
            "Kira, faiz vb. giderler arttı. Ltd. Şti. ile Tic. San. A.Ş. ortaklığı kuruldu.",
            ["Kira, faiz vb. giderler arttı.", "Ltd. Şti. ile Tic. San. A.Ş. ortaklığı kuruldu."],
        ),
        (
            "Neden düştü? Bilinmiyor! Açıklama bekleniyor.",
            ["Neden düştü?", "Bilinmiyor!", "Açıklama bekleniyor."],
        ),
        ("Satış %5,2 arttı. İhracat geriledi.", ["Satış %5,2 arttı.", "İhracat geriledi."]),
        ("Birinci satır\nİkinci satır", ["Birinci satır", "İkinci satır"]),
        (
            "Madde 3. bentte belirtildiği gibi devam edilir.",
            ["Madde 3. bentte belirtildiği gibi devam edilir."],
        ),
        ("", []),
    ],
)
def test_split_sentences(text: str, expected: list[str]) -> None:
    assert split_sentences(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Şirketin zararı 500 TL. Yönetim kurulu toplandı.",
            ["Şirketin zararı 500 TL.", "Yönetim kurulu toplandı."],
        ),
        (
            "Plan 2026. Yönetim kurulu onayladı.",
            ["Plan 2026.", "Yönetim kurulu onayladı."],
        ),
        (
            "Gündem: 1. Açılış yapıldı. 2. Divan seçildi.",
            ["Gündem: 1. Açılış yapıldı.", "2. Divan seçildi."],
        ),
    ],
)
def test_split_sentences_numbers_and_currency(text: str, expected: list[str]) -> None:
    assert split_sentences(text) == expected
