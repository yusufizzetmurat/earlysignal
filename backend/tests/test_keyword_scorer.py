import json
import shutil
from dataclasses import fields
from pathlib import Path

import pytest

from app.services.keyword_scorer import PHRASE_DIR, KeywordScorer, ScoreResult

LABELS = {
    "sentiment": {"positive", "neutral", "negative"},
    "confidence": {"high", "medium", "low"},
    "risk": {"high", "medium", "low"},
    "forward_guidance": {"quantified", "vague", "absent"},
}


@pytest.fixture(scope="module")
def scorer() -> KeywordScorer:
    return KeywordScorer()


def score(scorer: KeywordScorer, text: str) -> ScoreResult:
    result = scorer.score(text)
    assert result is not None
    return result


def test_phrase_lists_meet_the_minimum_size() -> None:
    for name in ("risk", "positive", "hedge"):
        data = json.loads((PHRASE_DIR / f"{name}_phrases.json").read_text(encoding="utf-8"))
        assert len(data["phrases"]) >= 30, name


def test_severe_risk_language_scores_high_risk_and_negative(scorer: KeywordScorer) -> None:
    result = score(
        scorer,
        "Şirketimiz hakkında konkordato talebinde bulunulmuştur. "
        "Takas yükümlülüğünde temerrüt oluşmuştur. Paylarda brüt takas uygulanacaktır.",
    )
    assert result.axes.risk == "high"
    assert result.axes.sentiment == "negative"


def test_neutral_procedural_text_scores_low_risk(scorer: KeywordScorer) -> None:
    result = score(scorer, "Adıyaman şubemiz faaliyetlerine başlamıştır. Kamuoyuna duyurulur.")
    assert result.axes.risk == "low"
    assert result.axes.sentiment in {"neutral", "positive"}


def test_suffixed_forms_match_stems(scorer: KeywordScorer) -> None:
    result = score(scorer, "Dönem zararı beklenenden yüksek gerçekleşti.")
    hits = {hit.phrase for s in result.sentences for hit in s.hits}
    assert "zarar" in hits


def test_negated_risk_counts_much_less(scorer: KeywordScorer) -> None:
    stated = score(scorer, "Şirketimizin temerrüt durumu oluşmuştur.")
    negated = score(scorer, "Şirketimizin herhangi bir temerrüt durumu bulunmamaktadır.")
    assert negated.axes.risk_p < stated.axes.risk_p / 2


@pytest.mark.parametrize(
    "text",
    [
        "Kurumsal Yönetim Tebliği uyarınca yönetim kurulu toplanmıştır.",
        "Riskin Erken Saptanması Komitesi üyeleri belirlenmiştir.",
        "Piyasa Bozucu Eylemler ve Tedbirler Tebliği'nin maddeleri hatırlatılmıştır.",
    ],
)
def test_known_false_positives_do_not_count(scorer: KeywordScorer, text: str) -> None:
    result = score(scorer, text)
    risk_hits = [h for s in result.sentences for h in s.hits if h.list_name == "risk"]
    assert [h.phrase for h in risk_hits if h.phrase in {"uyarı", "risk", "tedbir"}] == []


def test_longest_phrase_wins_within_a_list(scorer: KeywordScorer) -> None:
    result = score(scorer, "Likidite riski artmıştır.")
    phrases = [h.phrase for s in result.sentences for h in s.hits if h.list_name == "risk"]
    assert phrases == ["likidite riski"]


def test_positive_language_scores_positive(scorer: KeywordScorer) -> None:
    result = score(
        scorer,
        "Şirketimiz rekor kâr açıklamıştır. Güçlü büyüme ile beklentileri aştı. "
        "Pazar payını artırdı.",
    )
    assert result.axes.sentiment == "positive"
    assert result.axes.risk == "low"


def test_hedging_lowers_confidence(scorer: KeywordScorer) -> None:
    hedged = score(
        scorer,
        "Görüşmeler devam etmektedir ve henüz kesinleşmemiştir. "
        "Sonuç değişebilir, olası bir anlaşma muhtemelen ertelenebilir.",
    )
    plain = score(scorer, "Yönetim kurulu sermaye artırımına karar vermiştir.")
    assert hedged.axes.confidence == "low"
    assert plain.axes.confidence == "high"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2027 yılında net kârın %20 artmasını hedeflemekteyiz.", "quantified"),
        ("Önümüzdeki dönemde büyümeyi hedeflemekteyiz.", "vague"),
        ("Yönetim kurulu toplantısı yapılmıştır.", "absent"),
    ],
)
def test_forward_guidance(scorer: KeywordScorer, text: str, expected: str) -> None:
    assert score(scorer, text).axes.forward_guidance == expected


def test_attribution_sign_follows_the_language(scorer: KeywordScorer) -> None:
    result = score(
        scorer,
        "Şirketimizde temerrüt oluşmuştur. Yönetim kurulu toplanmıştır. Rekor kâr açıklanmıştır.",
    )
    warning, neutral, positive = (s.attribution for s in result.sentences)
    assert warning > 0
    assert neutral == 0
    assert positive < 0
    assert [s.index for s in result.sentences] == [0, 1, 2]


def test_outputs_are_valid_labels_and_probabilities(scorer: KeywordScorer) -> None:
    samples = [
        "Temerrüt oluşmuştur.",
        "Rekor kâr açıklandı.",
        "Görüşmeler devam etmektedir, henüz netleşmemiştir.",
        "Toplantı yapılmıştır.",
    ]
    for text in samples:
        axes = score(scorer, text).axes
        for axis, allowed in LABELS.items():
            assert getattr(axes, axis) in allowed
            assert 0.0 <= getattr(axes, f"{axis}_p") <= 1.0


def test_empty_text_gives_no_score(scorer: KeywordScorer) -> None:
    assert scorer.score("") is None
    assert scorer.score("  \n ") is None


def test_scoring_is_deterministic(scorer: KeywordScorer) -> None:
    text = "Temerrüt oluşmuştur. Görüşmeler devam etmektedir."
    assert scorer.score(text) == scorer.score(text)


def test_version_tracks_phrase_list_content(tmp_path: Path) -> None:
    copy = tmp_path / "lists"
    shutil.copytree(PHRASE_DIR, copy)
    assert KeywordScorer(copy).version == KeywordScorer().version
    assert KeywordScorer().version.startswith("rules-v1-")

    risk = json.loads((copy / "risk_phrases.json").read_text(encoding="utf-8"))
    risk["phrases"].append({"phrase": "yeni risk terimi", "weight": 1})
    (copy / "risk_phrases.json").write_text(json.dumps(risk), encoding="utf-8")
    assert KeywordScorer(copy).version != KeywordScorer().version


def test_no_advice_shaped_fields() -> None:
    from app.api.middleware.response_sanitiser import is_blocked
    from app.services.keyword_scorer import AxisScores, PhraseHit, SentenceResult

    for cls in (AxisScores, PhraseHit, SentenceResult, ScoreResult):
        assert not [f.name for f in fields(cls) if is_blocked(f.name)]


def _phrases(result: ScoreResult, kind: str) -> dict[str, float]:
    return {h.phrase: h.weight for s in result.sentences for h in s.hits if h.list_name == kind}


@pytest.mark.parametrize(
    "text",
    [
        "Yönetim kurulu, 2025 yılı için kâr payı dağıtılmamasına karar vermiştir.",
        "Sözleşme imzalanmamıştır.",
    ],
)
def test_negation_inside_the_matched_verb(scorer: KeywordScorer, text: str) -> None:
    result = score(scorer, text)
    assert all(w < 1.0 for w in _phrases(result, "positive").values())
    assert result.axes.sentiment != "positive"


def test_verbal_noun_is_not_negation(scorer: KeywordScorer) -> None:
    result = score(scorer, "Kâr payı dağıtılmasına karar verilmiştir.")
    assert max(_phrases(result, "positive").values()) == 1.0


@pytest.mark.parametrize(
    "text",
    [
        "Şirket aleyhine dava açılmıştır ve finansal tablolara etkisi bulunmamaktadır.",
        "Şirket hakkında icra takibi başlatılmış olup, faaliyetlerde herhangi bir aksama yoktur.",
        "Şirketimiz konkordato talep etmiştir ve bu durum geçici değildir.",
    ],
)
def test_negation_does_not_cross_into_another_clause(scorer: KeywordScorer, text: str) -> None:
    weights = _phrases(score(scorer, text), "risk")
    assert weights and all(w >= 1.0 for w in weights.values()), weights


@pytest.mark.parametrize(
    "text",
    [
        "Şirketimiz temerrüde düşmüştür.",
        "Temerrüdün giderilmesi için görüşmeler sürmektedir.",
        "Şirket borca batığa dönüşmüştür.",
        "Şirketimiz temerrüt halinde bulunmaktadır.",
        "Şirketimiz temerrüt halindedir.",
    ],
)
def test_softened_and_stative_default_forms_score_risk(scorer: KeywordScorer, text: str) -> None:
    assert score(scorer, text).axes.risk in {"medium", "high"}


@pytest.mark.parametrize(
    ("text", "kind", "phrase"),
    [
        ("Şirketin yeni yatırım projesi başarısız olmuştur.", "positive", "başarı"),
        ("Şirket, vergi teşvikinden istifade etmektedir.", "risk", "istifa"),
        ("Şirket rekor zarar açıklamıştır.", "positive", "rekor"),
    ],
)
def test_stem_collisions(scorer: KeywordScorer, text: str, kind: str, phrase: str) -> None:
    assert phrase not in _phrases(score(scorer, text), kind)


def test_record_loss_is_negative(scorer: KeywordScorer) -> None:
    assert score(scorer, "Şirket rekor zarar açıklamıştır.").axes.sentiment == "negative"


@pytest.mark.parametrize(
    "text",
    ["Ticari alacaklar 5 milyon TL tutarındadır.", "Şirketin ticari alacakları 50 gün vadelidir."],
)
def test_receivables_are_not_forward_looking(scorer: KeywordScorer, text: str) -> None:
    assert score(scorer, text).axes.forward_guidance == "absent"


@pytest.mark.parametrize(
    "text",
    [
        "Kâr veya zararda yeniden sınıflandırılmayacak diğer kapsamlı gelirler artmıştır.",
        "Gerçeğe uygun değer farkı kar/zarara yansıtılan finansal varlıklar raporlanmıştır.",
        "Ertelenmiş vergi varlığı ve yükü netleştirilerek gösterilmiştir.",
        "Durdurulan faaliyetlerden elde edilen gelir dipnotta açıklanmıştır.",
        "Riskten korunma amaçlı türev finansal araçlar kayda alınmıştır.",
        "Kredi riski, piyasa riski ve kur riski aşağıda açıklanmıştır.",
        "Faiz oranı riski ile operasyonel risk ayrıca yönetilmektedir.",
        "Sürdürülebilirlikle ilgili risk ve fırsatlar belirlenmektedir.",
        "Komite risk envanterini yılda bir kez gözden geçirir.",
        "Karşı karşıya olunan önemli risk ve belirsizliklerle birlikte dürüstçe yansıtmaktadır.",
    ],
)
def test_statement_line_items_are_not_risk_language(scorer: KeywordScorer, text: str) -> None:
    result = score(scorer, text)
    risk_hits = [h.phrase for s in result.sentences for h in s.hits if h.list_name == "risk"]
    assert risk_hits == []


def test_real_losses_and_liquidity_risk_still_count(scorer: KeywordScorer) -> None:
    for text in (
        "Şirket dönemi 2 milyar TL net zararla kapatmıştır.",
        "Şirketin likidite riski önemli ölçüde artmıştır.",
    ):
        hits = [h for s in score(scorer, text).sentences for h in s.hits if h.list_name == "risk"]
        assert hits, text


def test_long_documents_are_scored_at_equal_length(scorer: KeywordScorer) -> None:
    risky = "Şirket hakkında iflas davası açılmıştır."
    neutral = "Yönetim kurulu toplantısı olağan şekilde yapılmıştır."
    block = [risky] + [neutral] * 9
    short = score(scorer, " ".join(block * 4))  # 40 sentences: the reference length
    # the same risk density over a ten times longer report scores the same, not higher
    long = score(scorer, " ".join(block * 40))
    assert abs(long.axes.risk_p - short.axes.risk_p) < 0.01
    # one severe sentence in a 400-sentence report is diluted, not saturating
    buried = score(scorer, " ".join([risky] + [neutral] * 399))
    assert buried.axes.risk_p < short.axes.risk_p
