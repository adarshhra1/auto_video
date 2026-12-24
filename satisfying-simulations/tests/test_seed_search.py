import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import types
_engine = types.ModuleType("sse.simulation.engine")
_engine.SwordSplitterEngine = object
sys.modules.setdefault("sse.simulation.engine", _engine)
from sse.simulation import seed_search

SPEC = {"simulation": {"seed_search": {"seed_start": 1, "seed_end": 3}}}

def _result(seed, reasons, score=64.0, burst=16.49):
    return {"seed": seed, "valid": not reasons, "rejection_reasons": reasons,
            "total_score": score, "component_scores": {},
            "metrics": {"first_split_time_s": 0.87, "burst_time_s": burst,
                        "terminal_time_s": (burst or 20) + 2, "peak_entity_count": 706,
                        "accepted_splits": 705, "max_split_gap_s": 1.7,
                        "dead_section_ratio": 0.1, "safety_event_count": 127,
                        "burst_reached": burst is not None, "state": "post_burst"},
            "event_log_sha256": "x", "event_count": 1}

def test_best_candidate_selected_despite_low_score(monkeypatch, tmp_path):
    monkeypatch.setattr(seed_search, "evaluate_seed",
                        lambda spec, seed: _result(seed, [], 60 + seed))
    summary = seed_search.search_seeds(SPEC, out_dir=tmp_path)
    assert summary["selected"]["seed"] == 3 and summary["fallback"] is False

def test_invalid_state_never_selected(monkeypatch):
    monkeypatch.setattr(seed_search, "evaluate_seed",
                        lambda spec, seed: _result(seed, ["invalid_state"]))
    summary = seed_search.search_seeds(SPEC)
    assert summary["selected"] is None

class _FakeEventLog:
    events = [{"type": "split", "accepted": True, "time_s": 0.6,
               "entity_count_after": 2, "position_before": [540, 960],
               "velocity_before": [10, 10]},
              {"type": "safety_limit", "accepted": False, "time_s": 1.0,
               "rule_id": "speed_cap", "entity_count_after": 2}]
    def sha256(self): return "x"

def _fake_engine(burst, state="post_burst"):
    class E:
        def __init__(self, spec, seed=None):
            self.first_split_time = 0.6
            self.burst_time = burst
            self.time_s = (burst or 20.0) + 2.0
            self.state = state
            self.burst_reached = burst is not None
            self.safety_violations = []
            self.event_log = _FakeEventLog()
        def run(self): pass
    return E

def _spec():
    import json
    return json.loads((Path(__file__).resolve().parents[1] /
                       "batch_videos/tests/seed_fixture.json").read_text())

def test_cap_events_and_any_burst_time_never_rejected(monkeypatch):
    for burst in (8.0, 16.49, 40.0, None):
        monkeypatch.setattr(seed_search, "SwordSplitterEngine", _fake_engine(burst))
        r = seed_search.evaluate_seed(_spec(), 1)
        assert r["valid"] is True and r["rejection_reasons"] == []
        assert r["metrics"]["burst_time_s"] == burst
        assert r["metrics"]["safety_event_count"] == 1

def test_no_payoff_rejection_strings_in_seed_search():
    src = Path(seed_search.__file__).read_text()
    for bad in ("safety_cap_hit_before_payoff", "payoff_not_reached",
                "pre_payoff", "payoff_timing_outside"):
        assert bad not in src
