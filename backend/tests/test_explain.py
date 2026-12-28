"""Plain explanations under event lines and report changes."""

import re

import pytest

from app.services.explain import explain, highlights, lead_sentence


def test_a_trading_ban_list_is_explained_as_not_about_the_company() -> None:
    text = explain("SPK İşlem Yasağı Nedeniyle Pay Duyurusu", None, related_count=53)
    assert text is not None
    assert text.startswith("Şirketle ilgili bir karar değil") and "53 hisse" in text


def test_settlement_buy_ins_and_insider_notices_are_explained() -> None:
    # the notice names no one who failed, so the text does not say whose it is
    settlement = explain("Temerrüt İşlemi", "x", related_count=1) or ""
    assert "kime ait olduğunu duyuru söylemez" in settlement and "borcuyla" not in settlement
    insider = explain(
        "Kamuyu Aydınlatma Platformu Duyurusu",
        "Özel Durumlar Tebliği'nin 12-(4). maddesi gereğince yapılan açıklama",
        related_count=1,
    )
    assert insider is not None and "yönetim sorumluluğu" in insider


def test_a_companys_own_filing_has_no_canned_explanation() -> None:
    assert explain("Özel Durum Açıklaması (Genel)", "Genel Müdür İstifası", related_count=1) is None


def test_lead_sentence_skips_boilerplate_and_repeats_of_the_title() -> None:
    text = (
        "Sermaye Piyasası Kurulu kararı uyarınca devreye alınan Volatilite Bazlı Tedbir Sistemi "
        "(VBTS) kapsamında AKCAL.E payları 02/12/2026 tarihli işlemlerden 31/12/2026 tarihli "
        "işlemlere kadar açığa satışa ve kredili işlemlere konu edilemeyecektir. Not: ek bilgi."
    )
    lead = lead_sentence(text, "Pay Piyasasında Volatilite Bazlı Tedbir Sistemi")
    assert lead is not None and lead.endswith("konu edilemeyecektir.")
    boiler = "İlgili açıklama ekte yer almaktadır. Saygılarımızla."
    assert lead_sentence(boiler, None) is None


def test_long_leads_are_shortened_at_a_word() -> None:
    lead = lead_sentence("Şirketimiz " + "çok uzun bir açıklama metni " * 30 + "yapmıştır.", None)
    assert lead is not None and len(lead) <= 281 and lead.endswith("…")


def test_report_highlights_are_new_substantive_sentences_in_order() -> None:
    before = [
        "Şirketimiz İstanbul merkezli olarak faaliyet göstermekte ve büyümeyi sürdürmektedir."
    ]
    after = [
        before[0],
        "Bağlı ortaklığımız Örnek Katılım Bankası paylarının grup içinde Bozkır Finans Holding'e devri tamamlanmıştır.",
        "Kısa yeni cümle burada.",
        "Şirket, uluslararası finansal yapılanma sürecinde Londra merkezli bir yapı kurulmasına karar vermiştir.",
    ]
    assert highlights(before, after) == [after[1], after[3]]  # both name actions: in order


def test_a_list_of_tickers_is_not_a_lead() -> None:
    text = "A1AAA, BBBBB, CCCCC, DDDDD, EEEEE, FFFFF, GGGG, HHHHH, AKCAL, ORNEK. " + (
        "Sermaye Piyasası Kurulu kararı doğrultusunda işlem yapma yasağı getirilen "
        "yatırımcıların paylarına ait liste aşağıda yer almaktadır."
    )
    lead = lead_sentence(text, None)
    assert lead is not None and lead.startswith("Sermaye Piyasası Kurulu kararı")


def test_mkk_boilerplate_is_skipped() -> None:
    text = (
        "Bu açıklamanın MKK tarafından yapılıyor olması ilgili kişilerin, Tebliğ'in 12. "
        "Maddesi kapsamındaki diğer açıklama yükümlülüklerini ortadan kaldırmamaktadır."
    )
    assert lead_sentence(text, None) is None


def test_highlights_prefer_event_sentences_and_skip_headings() -> None:
    after = [
        "23 1. AKÇALI’NIN HALKA ARZ SÜRECİ Akçalı ilk halka arz edilen şirket oldu ve büyüdü.",
        "Şirketimiz çalışanlarına yönelik eğitim programlarını yıl boyunca sürdürmüş ve genişletmiştir.",
        "Bağlı ortaklığımız Örnek Katılım Bankası paylarının Bozkır Finans Holding'e devri tamamlanmıştır.",
    ]
    assert highlights([], after) == [after[2], after[1]]


def test_a_lead_ending_in_a_colon_continues_into_what_it_introduces() -> None:
    text = (
        "Şirketimizin tüzel kişi ortağının yönetim kurulu kararı kapsamında iletilen bildirimde;\n\n"
        "Şirket paylarından 10 milyar TL tutarında pay alımı yapılmasına karar verildiği belirtilmiştir."
    )
    lead = lead_sentence(text, None)
    assert lead is not None and "pay alımı yapılmasına" in lead


def test_the_count_comes_from_the_notice_when_known_and_is_omitted_otherwise() -> None:
    from app.services.explain import codes_in_text

    text = "DDDDD, FFFFF, GGGG, AKCAL, ORNEK\nSermaye Piyasası Kurulu kararı doğrultusunda..."
    assert codes_in_text(text) == ["DDDDD", "FFFFF", "GGGG", "AKCAL", "ORNEK"]
    known = explain("SPK İşlem Yasağı Nedeniyle Pay Duyurusu", None, related_count=5)
    unknown = explain("SPK İşlem Yasağı Nedeniyle Pay Duyurusu", None, related_count=1)
    assert known is not None and "Listede 5 hisse var" in known
    assert unknown is not None and "Listede" not in unknown and "hisse var" not in unknown


def test_lead_is_a_sentence_not_a_form_field_or_a_disclaimer() -> None:
    assert lead_sentence("GK'na Katılım İçin Pay Sahibi Olunması Gereken Son Tarih", None) is None
    mkk = (
        "Bu bildirimin MKK tarafından yapılıyor olması bildirimin içeriğinin teyit ya da "
        "tekeffül edildiği anlamına gelmez."
    )
    assert lead_sentence(mkk, None) is None
    lead = lead_sentence(
        "Şirketimiz Bağımsız Yönetim Kurulu Üyesi Sn. Deniz Örnek görevinden istifa etmiştir.", None
    )
    assert lead is not None and lead.endswith("istifa etmiştir.")


_VBTS_HEAD = (
    "Sermaye Piyasası Kurulu kararı uyarınca devreye alınan Volatilite Bazlı Tedbir Sistemi "
    "(VBTS) kapsamında "
)
# the first sentences and restatements of real notices; the exchange's ladder has four rungs
_VBTS_NOTICES = {
    "short": (
        _VBTS_HEAD + "AKCAL.E payları 02/12/2026 tarihli işlemlerden (seans başından) "
        "31/12/2026 tarihli işlemlere (seans sonuna) kadar açığa satışa ve kredili işlemlere "
        "konu edilemeyecektir. Not: VBTS kapsamında getirilen tedbirler ayrıca değerlendirilir."
    ),
    "gross": (
        _VBTS_HEAD + "BETAX.E, GAMAX.E, DELTA.E ve EPSIL.E paylarında 30/11/2026 tarihli "
        "işlemlerden (seans başından) 29/12/2026 tarihli işlemlere (seans sonuna) kadar brüt "
        "takas uygulanacaktır. İlgili payda halihazırda uygulanmakta olan ve VBTS kapsamında "
        "önceki aşamalarda tanımlanan tedbirler de (açığa satış ve kredili işlem yasağı "
        "tedbiri) brüt takas tedbirinin uygulandığı süre boyunca devam edecektir."
    ),
    "orders": (
        _VBTS_HEAD + "ZETAX.E ve THETA.E payları 06/03/2026 tarihli işlemlerden (seans "
        "başından) 03/04/2026 tarihli işlemlere (seans sonuna) kadar emir paketi tedbiri ile "
        'işlem görecektir. Emir paketi tedbiri, "piyasa emri ve piyasadan limite emir '
        'girişinin kısıtlanması" uygulamalarını kapsamaktadır. İlgili payda halihazırda '
        "uygulanmakta olan ve VBTS kapsamında önceki aşamalarda tanımlanan tedbirler de "
        "(açığa satış ve kredili işlem yasağı ile brüt takas tedbirleri) emir paketi "
        "tedbirlerinin uygulandığı süre boyunca devam edecektir."
    ),
    "single": (
        _VBTS_HEAD + "THETA.E payları 27/10/2025 tarihli işlemlerden (seans başından) "
        "26/11/2025 tarihli işlemlere (seans sonuna) kadar tek fiyat işlem yöntemi ile işlem "
        "görecektir. İlgili payda halihazırda uygulanmakta olan ve VBTS kapsamında önceki "
        "aşamalarda tanımlanan tedbirler de (açığa satış ve kredili işlem yasağı, brüt takas "
        "ve emir paketi tedbirleri) tek fiyat işlem yöntemi tedbirinin uygulandığı süre "
        "boyunca devam edecektir."
    ),
}


@pytest.mark.parametrize(
    ("notice", "rung", "ordinal", "span"),
    [
        ("short", 1, "Birinci", "02/12/2026–31/12/2026"),
        ("gross", 2, "İkinci", "30/11/2026–29/12/2026"),
        ("orders", 3, "Üçüncü", "06/03/2026–03/04/2026"),
        ("single", 4, "Dördüncü", "27/10/2025–26/11/2025"),
    ],
)
def test_volatility_measure_says_which_of_the_four_rungs(
    notice: str, rung: int, ordinal: str, span: str
) -> None:
    from app.services.explain import explain, vbts_step

    text = _VBTS_NOTICES[notice]
    step = vbts_step(text)
    assert step is not None and step[0] == rung and step[2] == span
    why = explain("Borsa Duyurusu", "Volatilite Bazlı Tedbir", related_count=2, text=text)
    assert why is not None
    assert f"{ordinal} basamak:" in why and span in why
    assert "basamaktan" not in why
    # the notices restate the earlier rungs that stay in force; the text says so from rung 2
    assert ("Önceki basamaklardaki tedbirler de sürüyor" in why) == (rung > 1)


def test_the_rung_is_read_from_the_first_sentence_only() -> None:
    from app.services.explain import vbts_step

    # the restatement names the earlier rungs, never decides the rung
    step = vbts_step(_VBTS_NOTICES["single"])
    assert step is not None and step[0] == 4
    assert vbts_step("Volatilite Bazlı Tedbir Sistemi kapsamında bir şey yapılacaktır.") is None
    assert vbts_step("Pay brüt takasla işlem görecektir.") is None  # not a VBTS notice
    assert vbts_step(None) is None


_BLOCKED_WORDS = re.compile(
    r"\b(al|sat|tut|tavsiye|öneri|hedef fiyat|buy|sell|hold|fırsat|kaçın|riskli|güvenli)\b",
    re.IGNORECASE,
)
# no judgement, cause or outcome in a sentence that has to be true for every filing of its type
_NO_JUDGEMENT = re.compile(
    r"\b(nedeniyle|sonucunda|yüzünden|kötü|iyi|olumsuz etki|değer kaybı|artıracak|düşecek)\b",
    re.IGNORECASE,
)


def test_every_event_type_has_its_text() -> None:
    from app.services.event_radar import event_types
    from app.services.explain import type_texts

    assert set(type_texts()) == set(event_types())


AUTHORITY_ONLY = {
    "circuit_breaker": "Borsa",
    "exchange_measure": "Borsa İstanbul",
    "settlement_default": "Takasbank",
    "late_filing": "KAP",
}


def test_type_sentences_are_varied_dateless_and_judge_nothing() -> None:
    from app.services.explain import type_texts

    for key, text in type_texts().items():
        variants = list(text.sentences_other)
        if key in AUTHORITY_ONLY:
            assert text.sentences_own is None, key
            assert all("{filer}" not in v for v in variants), key
            assert all(AUTHORITY_ONLY[key] in v for v in variants), key
        else:
            assert text.sentences_own, key
            variants += text.sentences_own
            assert len(text.sentences_own) >= 2, key
            assert all("{filer}" in v for v in text.sentences_other), key
        assert len(text.sentences_other) >= 2, key
        assert len(set(variants)) == len(variants), key  # no variant twice
        for sentence in variants:
            assert "{date}" not in sentence and "(" not in sentence, (key, sentence)
            assert sentence.endswith("."), (key, sentence)
            assert not _BLOCKED_WORDS.search(sentence), (key, sentence)
            assert not _NO_JUDGEMENT.search(sentence), (key, sentence)
        assert not _BLOCKED_WORDS.search(text.meaning), key
        assert not _NO_JUDGEMENT.search(text.meaning), key


def test_recurring_types_name_what_they_count() -> None:
    from app.services.event_radar import event_types
    from app.services.explain import type_texts

    for key, tag in event_types().items():
        if tag.severity == "recurring":
            assert type_texts()[key].count_noun, key


def test_only_sentences_on_risk_legal_or_management_discussion_are_featured() -> None:
    from app.services.explain import topic_highlights

    appointment = "Denetim Komitesi Başkanlığına Deniz ÖRNEK, Komite Üyesi olarak atanmışlardır."
    policy = "Banka TFRS 9 uyarınca beklenen kredi zararını hesaplarken iki farklı temerrüt olasılığı değeri kullanmaktadır."
    lawsuit = "Şirket aleyhine açılan davanın ilk duruşması 12 Ocak 2027 tarihinde yapılacaktır."
    going = "Bağımsız denetçi işletmenin sürekliliğine ilişkin önemli belirsizlik bulunduğunu belirtmiştir."
    assert topic_highlights([appointment, policy, lawsuit, going]) == [lawsuit, going]
    assert topic_highlights([appointment, policy]) == []
