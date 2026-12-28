"""Same-type comparison: prose sentences, alignment, and what changed between filings."""

import pytest

from app.services.text_changes import align, is_prose, prose_sentences


@pytest.mark.parametrize(
    "sentence",
    [
        "Şirketimiz likidite sıkışıklıklarına karşı gerekli tedbirleri zamanında almaktadır.",
        "Yönetim Kurulu, 2026 yılında yeni şubeler açılmasına karar vermiştir.",
    ],
)
def test_prose_is_kept(sentence: str) -> None:
    assert is_prose(sentence)


@pytest.mark.parametrize(
    "line",
    [
        "DİĞER FAALİYET GİDERLERİ (-) (262.449.278) (221.351.958) 8.1 Menkul Değerler Değer Düşüş Gideri -- --",
        "KARŞILIK GİDERLERİ (47.813.799) (14.133.041) 7.2 Beklenen Zarar Karşılıkları -- --",
        "TOPLAM VARLIKLAR 1.234.567 2.345.678",
        "Kısa bir satır.",
    ],
)
def test_tables_headings_and_fragments_are_not_prose(line: str) -> None:
    assert not is_prose(line)


def test_prose_sentences_skip_table_rows() -> None:
    text = (
        "Şirketimiz yıl içinde on iki yeni şube açarak hizmet ağını genişletmiştir. "
        "DİĞER FAALİYET GİDERLERİ (-) (262.449.278) (221.351.958) 8.1 Menkul Değerler -- --. "
        "Likidite riski yönetim kurulunca belirlenen politikalarla yakından izlenmektedir."
    )
    assert len(prose_sentences(text)) == 2


def test_alignment_ignores_restated_figures_and_finds_edits_and_new_text() -> None:
    before = [
        "Şirketimizin toplam aktifleri 1.200.000 TL seviyesine ulaşmış ve büyüme sürmüştür.",
        "Şirketimiz faaliyetlerini İstanbul merkezli olarak yürütmekte ve şube ağını genişletmektedir.",
        "Kar payı dağıtım politikası genel kurulda onaylanmış ve uygulanmaya devam etmektedir.",
    ]
    after = [
        "Şirketimizin toplam aktifleri 1.900.000 TL seviyesine ulaşmış ve büyüme sürmüştür.",  # figures
        "Şirketimiz faaliyetlerini İstanbul merkezli olarak yürütmekte ve şube ağını hızla genişletmektedir.",  # edit
        "Olası likidite sıkışıklıklarına karşı gerekli tedbirler zamanında alınmaktadır ve izlenmektedir.",  # new
    ]
    result = align(before, after)
    assert result.unchanged == 1 and result.edited == 1
    assert result.new == [after[2]]
    assert result.removed == [before[2]]
    assert result.new_share == pytest.approx(1 / 3)


def test_duplicate_and_restated_sentences_are_matched_one_to_one() -> None:
    x = "Şirketimiz faaliyetlerini İstanbul merkezli olarak yürütmekte ve büyümektedir."
    y = "Kar payı dağıtım politikası genel kurulda onaylanmış ve uygulanmaktadır."
    same = align([x, x, y], [x, x, y])
    assert (same.unchanged, same.new) == (3, [])
    assert align([x, x], []).removed == [x, x]


from app.services.text_changes import (  # noqa: E402
    dominant_language,
    in_language,
)


def _letters(n: int) -> str:
    return "".join(chr(97 + (n // 26**k) % 26) for k in range(3))


def sentences(topic: str, n: int = 12, *, drop: int = 0, extra: int = 0) -> list[str]:
    """n distinct Turkish prose sentences of one topic, none alike. `drop` of the first are replaced
    by new ones (what a later report changes), `extra` are appended."""
    seed = sum(map(ord, topic)) * 50

    def one(i: int) -> str:
        words = " ".join(f"{topic}kelime{_letters(seed + i * 9 + j)}" for j in range(8))
        return f"Şirketimiz {words} ve izlenmektedir."

    return [one(i + (1000 if i < drop else 0)) for i in range(n)] + [
        one(2000 + i) for i in range(extra)
    ]


def english(n: int = 12) -> list[str]:
    return [
        f"The group reported that the {_letters(i)}{_letters(i + 5)} of the portfolio was stable "
        f"and the board has reviewed the {_letters(i + 9)} for the period."
        for i in range(n)
    ]


def test_language_of_sentences() -> None:
    assert dominant_language(sentences("x")) == "tr"
    assert dominant_language(english()) == "en"
    assert len(in_language([*sentences("x", 4), *english(3)], "tr")) == 4
