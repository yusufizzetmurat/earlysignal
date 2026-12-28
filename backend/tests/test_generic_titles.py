"""Generic titles: when the type's sentence heads a row instead of the filing's own title."""

import re
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


def _folded(title: str) -> str:
    t = " ".join(title.split()).replace("I", "ı").replace("İ", "i").lower()
    return re.sub(r"(\s+hk\.?|\.)$", "", t)


def test_generic_titles_are_the_ones_kap_gives_to_everything() -> None:
    from app.services.explain import generic_title_patterns

    patterns = [re.compile(p) for p in generic_title_patterns()]

    def generic(title: str) -> bool:
        return any(p.search(_folded(title)) for p in patterns)

    for title in (
        "Özel Durum Açıklaması (Genel)",
        "Finansal Rapor",
        "Özel Durumlar Tebliği'nin 12-(4). maddesi gereğince yapılan açıklama",
        "Kamuyu Aydınlatma Platformu Duyurusu",
        "Açıklama",
    ):
        assert generic(title), title
    # a title a person wrote about this filing leads
    for title in (
        "Şirketimize Kayyım Atanması Hakkında",
        "Pay devir işlemleri kapsamında Rekabet Kurumu'na izin başvurusu",
        "Bağımsız Yönetim Kurulu Üyesi İstifası Hakkında",
        "Finansal Rapor Ek Süre Taleplerine İlişkin SPK Değerlendirmesi",
    ):
        assert not generic(title), title


def _frontend_list(name: str) -> list[str]:
    source = (FRONTEND / "lib" / "copy.ts").read_text()
    block = source[source.index(f"export const {name} = [") :]
    block = block[: block.index("];")]
    return [m.replace("\\\\", "\\") for m in re.findall(r'^\s*"(.*)",$', block, flags=re.M)]


def test_the_frontend_copy_of_the_generic_titles_equals_the_yaml() -> None:
    from app.services.explain import generic_title_patterns

    assert _frontend_list("GENERIC_TITLES") == list(generic_title_patterns())


def test_the_frontend_knows_every_screener_question() -> None:
    from app.services.screener import questions

    assert _frontend_list("SCREENER_KEYS") == [q.key for q in questions()]
