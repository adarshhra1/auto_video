"""QA rubric scoring helper tests (Phase 8)."""
from __future__ import annotations

from sse.validation.qa import evaluate_qa


def _full_scores(spec: dict) -> dict[str, float]:
    return {key: float(value) for key, value in spec["qa"]["score_weights"].items()}


def test_perfect_score_passes(template_spec) -> None:
    report = evaluate_qa(template_spec, _full_scores(template_spec))
    assert report["passed"] is True
    assert report["total_score"] == 100.0
    assert report["errors"] == []


def test_threshold_boundary_and_category_floor(template_spec) -> None:
    scores = _full_scores(template_spec)
    scores["theme_originality"] = 0.0
    scores["ending_loop"] = 0.0
    # 85 total but two categories below the 60% floor: fails.
    report = evaluate_qa(template_spec, scores)
    assert report["total_score"] == 85.0
    assert report["passed"] is False
    assert any("below 60% floor" in err for err in report["errors"])

    scores = _full_scores(template_spec)
    scores["visual_asset_design"] -= 16.0  # 9/25 below 60%
    report = evaluate_qa(template_spec, scores)
    assert report["total_score"] == 84.0
    assert report["passed"] is False
    assert any("total score 84.00 below pass threshold 85" in err for err in report["errors"])


def test_missing_unknown_out_of_range_and_rejections(template_spec) -> None:
    scores = _full_scores(template_spec)
    scores.pop("sound_design")
    report = evaluate_qa(template_spec, scores)
    assert report["passed"] is False
    assert any("missing category scores" in err for err in report["errors"])

    scores = _full_scores(template_spec)
    scores["invented_category"] = 5.0
    scores["theme_originality"] = 999.0
    report = evaluate_qa(template_spec, scores)
    assert report["passed"] is False
    assert any("unknown category scores" in err for err in report["errors"])
    assert any("outside 0.." in err for err in report["errors"])

    report = evaluate_qa(
        template_spec,
        _full_scores(template_spec),
        critical_defects=["pre-payoff wall leak"],
        automatic_rejections=["pre_payoff_escape_or_broken_collision"],
    )
    assert report["passed"] is False
    assert any("critical defects" in err for err in report["errors"])
    assert any("automatic rejection" in err for err in report["errors"])


def test_non_finite_or_non_numeric_scores_never_pass(template_spec) -> None:
    for bad_value in (float("nan"), float("inf"), "10", True, None):
        scores = _full_scores(template_spec)
        scores["visual_asset_design"] = bad_value
        report = evaluate_qa(template_spec, scores)
        assert report["passed"] is False
        assert any("finite number" in err for err in report["errors"])
