from app.services.keyword_scorer import AxisScores


def merge(rule: AxisScores, model: AxisScores | None = None) -> AxisScores:
    if model is not None:
        raise NotImplementedError("model scores arrive with Phase 2 (BERTurk)")
    return rule
