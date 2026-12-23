"""Contract tests for the Satisfying Simulation Engine local kit."""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import validate_concept as vc
from simengine.audio import AudioEvent, synthesize
from simengine.modes import FPS, create_mode

SPEC_DIR = ROOT / "concepts"


def _spec(name: str) -> dict:
    return json.loads((SPEC_DIR / name).read_text())


def test_template_and_all_concepts_validate() -> None:
    template = json.loads((ROOT / "concept-spec.template.json").read_text())
    assert vc.validate_spec(template) == []
    specs = sorted(SPEC_DIR.glob("*.json"))
    assert len(specs) >= 8
    formats = set()
    for path in specs:
        spec = json.loads(path.read_text())
        assert vc.validate_spec(spec) == [], (path.name, vc.validate_spec(spec))
        formats.add(spec["sub_format"])
    assert formats == set("ABCDEFGH")


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: s.update(changed_surface_elements=["only one"]),
        lambda s: s.update(duration_seconds=90),
        lambda s: s.update(sub_format="C", counter_type=None),
        lambda s: s.update(sub_format="D", prediction_choice=None),
        lambda s: s.update(sub_format="E", prediction_choice=None, single_variable=None),
        lambda s: s.update(sub_format="G", flat_2d=False),
        lambda s: s.update(fps=60),
        lambda s: s.update(seed="123"),
        lambda s: s.update(width=1920, height=1080),
        lambda s: s.update(palette=["#000000", "#111111", "#222222", "#333333"]),
        lambda s: s.update(sub_format="B", hook_text="one two three four five six"),
    ],
)
def test_validator_rejects_bad_specs(mutate) -> None:
    spec = json.loads((ROOT / "concept-spec.template.json").read_text())
    mutate(spec)
    assert vc.validate_spec(spec)


def test_validator_allows_empty_hook_only_for_a() -> None:
    spec = json.loads((ROOT / "concept-spec.template.json").read_text())
    a = copy.deepcopy(spec)
    a.update(sub_format="A", hook_text="", flat_2d=False, prediction_choice=None)
    assert vc.validate_spec(a) == []
    b = copy.deepcopy(spec)
    b.update(sub_format="B", hook_text="")
    assert any("hook_text" in err for err in vc.validate_spec(b))


def test_simulations_are_deterministic_and_resolve() -> None:
    for path in sorted(SPEC_DIR.glob("*.json")):
        spec = json.loads(path.read_text())
        first = create_mode(spec)
        for i in range(1, first.nframes):
            t = i / FPS
            first.current_t = t
            first.step(t, 1.0 / FPS)
        second = create_mode(spec)
        for i in range(1, second.nframes):
            t = i / FPS
            second.current_t = t
            second.step(t, 1.0 / FPS)
        assert first.summary() == second.summary(), path.name
        assert [e.to_dict() for e in first.events] == [e.to_dict() for e in second.events]
        assert first.finished_time is not None, f"{path.name} never reaches payoff"
        assert 0.5 <= first.finished_time <= spec["duration_seconds"], path.name


def test_audio_synth_writes_stereo_48k(tmp_path: Path) -> None:
    events = [
        AudioEvent(time=0.1, kind="pop", intensity=0.6, frequency=700.0),
        AudioEvent(time=0.5, kind="payoff", intensity=1.0, frequency=329.63),
    ]
    wav = tmp_path / "a.wav"
    stats = synthesize(events, 1.5, wav, seed=7)
    assert stats["events_sounded"] == 2
    assert wav.exists() and wav.stat().st_size > 44
    import wave

    with wave.open(str(wav)) as fh:
        assert fh.getframerate() == 48000
        assert fh.getnchannels() == 2
        assert fh.getsampwidth() == 2
        assert abs(fh.getnframes() - int(1.5 * 48000)) <= 2


def test_preview_render_produces_sheet_cover_and_report(tmp_path: Path) -> None:
    from simengine.render import render_video

    report = render_video(SPEC_DIR / "c_hopper_escape.json", preview=True, out_dir=tmp_path)
    assert Path(report["output"]).exists()
    assert Path(report["contact_sheet"]).exists()
    assert Path(report["cover"]).exists()
    assert Path(report["output"]).stat().st_size > 50_000
    assert report["preview"] is True
    assert report["verify"]["video"]["width"] == 720
    assert report["verify"]["video"]["height"] == 1280
    assert report["seed"] == 2041
    assert report["spec_sha256"]
    assert report["output_sha256"]
