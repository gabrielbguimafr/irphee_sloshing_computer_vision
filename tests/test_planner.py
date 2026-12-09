"""Plan of a series: f₁, the frequency for the hexapod of each Ω, the names of the videos."""

import math
import os

import numpy as np
import pytest

from slosh import planner as P
from slosh.physics import natural_frequency


# ----------------------------------------------------------------- list of Ω
def test_irregular_list_with_ranges_and_values():
    text = "0.90:0.01:0.94  0.945:0.0025:0.96\n0.97; 0.98, 1.00 0.95"
    assert P.parse_omegas(text) == [0.9, 0.91, 0.92, 0.93, 0.94, 0.945, 0.9475, 0.95, 0.9525, 0.955,
                                    0.9575, 0.96, 0.97, 0.98, 1.0]


def test_range_includes_its_end_without_float_noise():
    assert P.parse_omegas("0.9:0.01:1.0")[-1] == 1.0
    assert P.parse_omegas("0.9:0.01:1.0") == [round(0.9 + 0.01 * k, 2) for k in range(11)]
    assert P.parse_omegas("0.9:0.03:1.0") == [0.9, 0.93, 0.96, 0.99]      # end not on the grid


def test_decimal_comma_alone_is_a_number():
    assert P.parse_omegas("0,95") == [0.95]
    assert P.parse_omegas("0,95 1,00") == [0.95, 1.0]
    assert P.parse_omegas("0.9,0.95") == [0.9, 0.95]                    # comma between numbers


def test_empty_list():
    assert P.parse_omegas("") == []
    assert P.parse_omegas("  \n ") == []


@pytest.mark.parametrize("text, part", [("abc", "abc"), ("0.9:0:1", "step"), ("0.9:0.01", "start:step:end"),
                                        ("1:0.1:0.9", "end"), ("-0.5", "positive"),
                                        ("0.9:0.0000001:1", "too many"), ("nan", "nan")])
def test_bad_pieces_are_named(text, part):
    with pytest.raises(ValueError, match=part):
        P.parse_omegas(text)


def test_format_reads_back():
    o = P.parse_omegas("0.9:0.01:0.95 0.9475 1")
    assert P.format_omegas(o) == "0.900 0.910 0.920 0.930 0.940 0.9475 0.950 1.000"
    assert P.parse_omegas(P.format_omegas(o)) == o


# ----------------------------------------------------------------- frequencies
def test_f1_of_the_series_and_rounding_for_the_hexapod():
    p = P.plan(500, 400, [0.9, 0.95, 1.01], "064_4000")
    f1, w1 = natural_frequency(500, 400)
    assert p.f1 == pytest.approx(1.24135, abs=1e-5) and p.f1 == pytest.approx(f1)
    assert p.omega1 == pytest.approx(w1)
    assert p.omega1 == pytest.approx(math.sqrt(9.81 * math.pi / 0.5 * math.tanh(math.pi * 0.4 / 0.5)))
    r = p.runs[1]
    assert r.f_exact == pytest.approx(0.95 * f1)
    assert r.f_set == round(0.95 * f1, 4) == 1.1793
    assert r.omega_set == pytest.approx(r.f_set / f1)
    assert abs(r.omega_set - 0.95) < 0.5e-4 / f1 + 1e-12            # the rounding moves Ω very little
    assert r.period == pytest.approx(1 / r.f_set)
    assert [x.video for x in p.runs] == ["064_4000_0900.mp4", "064_4000_0950.mp4", "064_4000_1010.mp4"]
    assert not p.warnings


def test_names_keep_three_decimals_and_warn():
    p = P.plan(500, 400, [0.9475, 0.9525, 0.95], "exp_")
    assert [r.code for r in p.runs] == ["0948", "0953", "0950"]       # half up, both ways
    assert any("0.9475 → 0948" in w for w in p.warnings)
    p = P.plan(500, 400, [0.9501, 0.9504])
    assert any("0950" in w and "0.9501" in w for w in p.warnings)     # same name for two Ω


def test_prefix_and_extension():
    assert P.video_prefix("064_4000") == "064_4000_"
    assert P.video_prefix("064_4000_") == "064_4000_"
    assert P.video_prefix("  ") == ""
    assert P.plan(500, 400, [1.0], "", ".avi").runs[0].video == "1000.avi"


def test_bad_tank():
    with pytest.raises(ValueError):
        P.plan(0, 400, [1.0])


def test_texts_for_the_hexapod_and_a_spreadsheet():
    p = P.plan(500, 400, [0.9, 1.0], "s")
    assert P.frequencies_text(p) == "1.1172\n1.2414\n"
    lines = P.table_text(p, ";", {"0900": "processed"}).splitlines()
    assert lines[0] == "Omega;f_hexapod_Hz;T_s;Omega_set;video;state"
    assert lines[1].split(";") == ["0.900", "1.1172", "0.8951", "0.9000", "s_0900.mp4", "processed"]
    assert lines[2].endswith(";s_1000.mp4;")


def test_shallow_water_matches_the_limit():
    """h ≪ L: ω₁ → π √(g h) / L (long waves)."""
    p = P.plan(1000, 10, [1.0])
    assert p.omega1 == pytest.approx(np.pi * np.sqrt(9.81 * 0.01) / 1.0, rel=1e-3)


# ----------------------------------------------------------------- panel (Qt)
@pytest.fixture
def qt(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    QSettings.setDefaultFormat(QSettings.IniFormat)
    app = QApplication.instance() or QApplication([])
    path = str(tmp_path / "cfg.ini")
    monkeypatch.setattr("slosh.gui.planner_panel._settings", lambda: QSettings(path, QSettings.IniFormat))
    return app


def test_panel_computes_and_remembers(qt, tmp_path):
    from slosh.gui.planner_panel import PlannerPanel
    w = PlannerPanel(remember=True)
    w.prefix_edit.setText("064_4000")
    w.omegas_edit.setPlainText("0.94:0.005:0.95 1.0")
    w.update_plan()
    assert w.table.rowCount() == 4
    assert w.table.item(0, 1).text() == "1.1669"
    assert w.table.item(3, 4).text() == "064_4000_1000.mp4"
    assert "1.2414" in w.mode_label.text()
    assert w.error_label.isHidden()

    out = w.save_csv(str(tmp_path / "plan.csv"))
    assert out.read_text(encoding="utf-8").splitlines()[1].startswith("0.940;1.1669;")

    w2 = PlannerPanel(remember=True)                       # the next start: same inputs
    assert w2.omegas_edit.toPlainText() == "0.94:0.005:0.95 1.0"
    assert w2.prefix_edit.text() == "064_4000"
    assert w2.table.rowCount() == 4


def test_panel_shows_errors_without_losing_the_tank(qt):
    from slosh.gui.planner_panel import PlannerPanel
    w = PlannerPanel()
    w.omegas_edit.setPlainText("0.9 abc")
    w.update_plan()
    assert not w.error_label.isHidden() and "abc" in w.error_label.text()
    assert w.table.rowCount() == 0
    assert "f₁" in w.mode_label.text()
    assert not w.copy_button.isEnabled()


def test_panel_of_a_folder_marks_the_runs(qt):
    from slosh.gui.planner_panel import PlannerPanel
    w = PlannerPanel(with_state=True)
    w.set_series(500, 400, "exp_", ".mp4", [0.9, 0.95], {"0900", "0950"}, {"0900"})
    assert w.omegas_edit.toPlainText() == "0.900 0.950"           # its own Ω to start with
    assert [w.table.item(i, 5).text() for i in range(2)] == ["processed", "recorded"]
    w.omegas_edit.setPlainText(w.omegas_edit.toPlainText() + " 0.9475")
    w.update_plan()
    states = {w.table.item(i, 4).text(): w.table.item(i, 5).text() for i in range(w.table.rowCount())}
    assert states["exp_0948.mp4"] == "to record"
    assert "1 to record" in w.count_label.text()


def test_home_has_the_planner_and_a_plan_tab(qt, tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    path = str(tmp_path / "home.ini")
    f = lambda *a, **k: QSettings(path, QSettings.IniFormat)  # noqa: E731
    for mod in ("home", "theme", "processing"):
        monkeypatch.setattr(f"slosh.gui.{mod}._settings", f)
    from slosh.gui.home import HomePage
    h = HomePage()
    h.lab_configs = lambda: []
    assert h.planner.isVisibleTo(h.stack.widget(0))
    exp = tmp_path / "exp"
    exp.mkdir()
    for code in ("0900", "0950"):
        (exp / f"exp_{code}.mp4").write_bytes(b"0")
    h.open_folder(exp)
    assert h.tabs.isTabVisible(3)
    fp = h.folder_planner
    assert fp.omegas_edit.toPlainText() == "0.900 0.950"
    assert fp.table.item(0, 4).text() == "exp_0900.mp4"
    assert fp.table.item(0, 5).text() == "recorded"
