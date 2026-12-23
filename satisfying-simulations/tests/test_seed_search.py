import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
# engine import is heavy/physics; stub it -- evaluate_seed is monkeypatched
import types  # noqa: E402
_engine = types.ModuleType("sse.simulation.engine")
_engine.SwordSplitterEngine = object
sys.modules.setdefault("sse.simulation.engine", _engine)
from sse.simulation import seed_search  # noqa: E402


def _result(seed, reasons, score=64.0, payoff=16.49):
    return {"seed": seed, "valid": not reasons,
            "rejection_reasons": reasons, "total_score": score,
            "component_scores": {},
            "metrics": {"first_split_time_s": 0.87,
                        "payoff_time_s": payoff,
                        "terminal_time_s": payoff + 2,
                        "peak_entity_count": 706,
                        "accepted_splits": 705,
                        "max_split_gap_s": 1.7, "dead_section_ratio": 0.1,
                        "safety_event_count": 0,
                        "pre_payoff_safety_count": 0,
                        "payoff_reached": True, "state": "post_burst"},
            "event_log_sha256": "x", "event_count": 1}


SPEC = {"simulation": {"seed_search": {"seed_start": 1, "seed_end": 3}}}


def test_soft_fallback_selects_best_safe(monkeypatch, tmp_path):
    soft = ["score_below_threshold"]
    monkeypatch.setattr(seed_search, "evaluate_seed",
                        lambda spec, seed: _result(seed, soft, 60 + seed))
    summary = seed_search.search_seeds(SPEC, out_dir=tmp_path)
    assert summary["fallback"] is True
    assert summary["selected"]["seed"] == 3
    import json
    payload = json.loads((tmp_path / "selected-seed.json").read_text())
    assert payload["selected_seed"] == 3 and payload["fallback"] is True


def test_hard_reasons_never_fall_back(monkeypatch):
    monkeypatch.setattr(
        seed_search, "evaluate_seed",
        lambda spec, seed: _result(
            seed, ["pre_payoff_escape_or_invalid_state"]))
    summary = seed_search.search_seeds(SPEC)
    assert summary["selected"] is None and summary["fallback"] is False


class _FakeEventLog:
    events = [{"type": "split", "accepted": True, "time_s": 0.6,
               "entity_count_after": 2, "position_before": [540, 960],
               "velocity_before": [10, 10]}]
    def sha256(self):
        return "x"


def _fake_engine(payoff):
    class E:
        def __init__(self, spec, seed=None):
            self.first_split_time = 0.6
            self.burst_time = payoff
            self.time_s = payoff + 2.0
            self.state = "post_burst"
            self.payoff_reached = True
            self.safety_violations = []
            self.event_log = _FakeEventLog()
        def run(self):
            pass
    return E


def _spec_with_legacy_payoff_fields():
    import copy, json
    spec = json.loads((Path(__file__).resolve().parents[1] /
                       "batch_videos/tests/seed_fixture.json").read_text())
    ss = spec["simulation"]["seed_search"]
    # Legacy fields present: must be accepted and ignored.
    ss["acceptance_thresholds"]["payoff_seconds"] = [17.5, 22.5]
    ss["scoring_weights"]["payoff_timing_impact"] = 0.15
    return spec


def test_payoff_time_never_rejected_early_or_late(monkeypatch):
    # Adarsh 2026-12-23: payoff whenever fill threshold reached.
    for payoff in (8.0, 16.49, 40.0):
        monkeypatch.setattr(seed_search, "SwordSplitterEngine",
                            _fake_engine(payoff))
        r = seed_search.evaluate_seed(_spec_with_legacy_payoff_fields(), 1)
        assert "payoff_timing_outside_target" not in r["rejection_reasons"]
        assert "payoff_timing_impact" not in r["component_scores"]
        assert r["metrics"]["payoff_time_s"] == payoff
