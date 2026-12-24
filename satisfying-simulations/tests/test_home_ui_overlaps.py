"""Home UI overlap regressions: KPI cards, header, bulk bar, chips."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "review_ui.py").read_text()


def test_kpi_cards_are_styled_grid_not_inline_buttons():
    assert ".kpi-grid {" in CSS
    assert "grid-template-columns: repeat(auto-fit, minmax(148px, 1fr))" in CSS
    assert ".kpi-card {" in CSS and "flex-direction: column" in CSS
    assert ".kpi-sub {" in CSS and "overflow-wrap: anywhere" in CSS


def test_header_wraps_before_clashing_at_1280():
    assert "@media (max-width: 1280px)" in CSS
    assert ".toolbar { grid-column: 1 / -1" in CSS
    assert "flex-wrap: wrap" in CSS
    assert "--header-h: 150px" in CSS


def test_bulk_bar_accounts_for_sidebar_and_toast_clears_it():
    assert "left: calc(50% + (var(--sidebar-w) / 2))" in CSS
    assert "max-width: min(calc(100vw - var(--sidebar-w) - 2rem), 720px)" in CSS
    assert "bottom: 5.5rem" in CSS  # toast root above bulk bar


def test_card_chips_and_actions_cannot_overflow():
    chip = CSS.split(".chip {", 1)[1].split("}", 1)[0]
    assert "white-space: normal" in chip
    assert "max-width: 100%" in chip
    assert ".card-face-actions .primary" in CSS
    assert "flex: 1 1 100%" in CSS


def test_media_badge_clears_video_controls():
    badge = CSS.split(".media-badge {", 1)[1].split("}", 1)[0]
    assert "top: 0.55rem" in badge
    assert "bottom:" not in badge
    assert "z-index: 3" in badge


def test_no_native_confirm_and_panel_var_defined():
    js = CSS.split("DASHBOARD_JS", 1)[1]
    assert "confirm(" not in re.sub(r"//[^\n]*", "", js)
    assert "--panel-inset:" in CSS


def test_primary_button_text_wraps_not_clips():
    btn = CSS.split(".card-face-actions button {", 1)[1].split("}", 1)[0]
    assert "white-space: normal" in btn
    assert "overflow-wrap: anywhere" in btn
    assert "min-width: 0" in btn


def test_drawer_header_copy_id_not_clipped():
    header = CSS.split(".drawer-header {", 1)[1].split("}", 1)[0]
    assert "flex-wrap: wrap" in header
    assert "padding: 1rem 1.5rem 1rem 1.25rem" in header
    btn = CSS.split(".drawer-header button {", 1)[1].split("}", 1)[0]
    assert "flex: 0 0 auto" in btn
    assert "white-space: nowrap" in btn
