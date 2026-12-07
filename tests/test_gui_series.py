"""Home → Overview of a series: next step, curves, what is pending, last processing (gui.series_data,
gui.series_panel)."""

import os

import numpy as np
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from test_gui_progress import _dat, _folder  # noqa: E402

from slosh import runlog  # noqa: E402
from slosh.config import load_config  # noqa: E402
from slosh.gui.progress import experiment_progress  # noqa: E402
from slosh.gui.scan import summarize  # noqa: E402
from slosh.gui.series_data import history_line, next_step, series_overview  # noqa: E402


@pytest.fixture(scope="module")
def app():
    QSettings.setDefaultFormat(QSettings.IniFormat)
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    path = str(tmp_path / "cfg.ini")
    f = lambda: QSettings(path, QSettings.IniFormat)  # noqa: E731
    for mod in ("home", "theme", "processing", "main_window"):
        monkeypatch.setattr(f"slosh.gui.{mod}._settings", f)
    monkeypatch.setenv("SLOSH_HOME", str(tmp_path / "ws"))
    from slosh.gui.main_window import MainWindow
    w = MainWindow()
    yield w
    w.close()


def _overview(v, p):
    cfg = load_config(p)
    s = summarize(v)
    return series_overview(s, p, cfg, experiment_progress(s, p, cfg))


# ------------------------------------------------------------------ the data (no Qt)
def test_what_a_new_series_still_needs(tmp_path):
    v, p = _folder(tmp_path)
    ov = _overview(v, p)
    assert ov.title == "t" and ("depth 400 mm", "Still-water depth ([tank] water_depth_mm)") in ov.facts
    assert ov.next_step.name == "Calibration" and ov.next_text == "Calibrate the setup"
    acts = [(i.action, i.codes) for i in ov.issues]
    assert ("calibration", []) in acts
    assert ("tick", ["0900", "0950"]) in acts                          # not processed yet
    assert ("add", ["1000"]) in acts                                   # a video the configuration does not list
    assert ov.curves == {} and ov.history == []


def test_curves_history_and_the_last_run_of_each_video(tmp_path):
    v, p = _folder(tmp_path)
    data = tmp_path / "out" / "data"
    _dat(data / "cm_x_0900.dat")
    _dat(data / "response_cm_x.dat", [(0.95, 3.0, 0.1), (0.90, 1.0, 0.1)])
    _dat(data / "response_phase.dat", [(0.90, -10.0, 1.0), (0.95, -120.0, 2.0)])
    runlog.append(data, {"when": "2026-12-06T14:05:00", "user": "u", "freq": "0950", "state": "failed",
                         "error": "FileNotFoundError: Could not open the video"})
    runlog.append(data, {"when": "2026-12-06T14:07:00", "user": "u", "freq": "0900", "state": "done",
                         "results": {"x_hat_pct": 1.0}, "warnings": ["a dot rebuilt from the other in 9 %"]})
    ov = _overview(v, p)
    np.testing.assert_allclose(ov.curves["cm_x"].omega, [0.90, 0.95])  # sorted by Ω
    assert set(ov.curves) == {"cm_x", "phase"}
    texts = [i.text for i in ov.issues]
    assert any(t.startswith("1 video failed at the last run: 0950") for t in texts)
    assert any(t.startswith("1 video with quality warnings: 0900") for t in texts)
    assert any(t.startswith("1 video not processed yet: 0950") for t in texts)
    assert [e["freq"] for e in ov.history] == ["0900", "0950"]          # newest first
    assert history_line(ov.history[0]) == "06/12 14:07 · u · 0900  ✓  X̂ 1.00 %  ⚠"
    assert "✗  FileNotFoundError" in history_line(ov.history[1])


def test_next_step_counts_the_videos_left():
    from slosh.gui.progress import DONE, PARTIAL, TODO, Step
    steps = [Step("Configuration", "", DONE), Step("Calibration", "", DONE), Step("Processing", "", PARTIAL),
             Step("Damping", "", TODO)]
    assert next_step(steps, 3)[1] == "Process the 3 videos left"
    assert next_step(steps, 1)[1] == "Process the video left"
    assert next_step([Step("Duffing", "", DONE)]) == (None, "")


# ------------------------------------------------------------------ the page
def test_the_overview_leads_to_each_place(window, tmp_path):
    v, p = _folder(tmp_path)
    home = window.home
    home.open_folder(v)
    assert home.tabs.currentIndex() == 0 and home.tabs.isTabVisible(0)
    panel = home.series_panel
    assert panel.title.text() == "t" and panel.next_button.text().startswith("Calibrate the setup")
    assert home.process_button.objectName() != "primary"               # one main button: the next step
    texts = panel.issue_texts()
    k = next(i for i, t in enumerate(texts) if "not processed yet" in t)
    panel.issue_button(k).click()                                      # Process them… → ticked on Processing
    assert window.current_page_key() == "processing"
    assert [j.state for j in window.processing.queue.jobs] == ["waiting", "waiting"]

    window.show_step("Home")
    panel.next_button.click()                                          # Calibrate the setup →
    assert window.current_page_key() == "calibration"

    data = tmp_path / "out" / "data"
    _dat(data / "response_cm_x.dat", [(0.90, 1.0, 0.1), (0.95, 3.0, 0.1)])
    window.home.update_progress()
    assert panel.canvas.isVisibleTo(panel) and not panel.no_curves.isVisibleTo(panel)
    panel.results_requested.emit("r_cm_x")                             # a click on the X̂ curve
    assert window.current_page_key() == "results" and window.results.current_view().key == "r_cm_x"
    assert [str(s.source) for s in window.results.sets] == [str(data)]

    home.navigate(tmp_path / "out")                                    # not a series: the files only
    assert not home.tabs.isTabVisible(0) and home.tabs.currentIndex() == 2
    assert home.process_button.objectName() == "primary"


def test_a_dropped_file_opens_on_the_files(window, tmp_path):
    v, p = _folder(tmp_path)
    window.home.open_folder(v, select="exp_0900.mp4")
    assert window.home.tabs.currentIndex() == 2                     # Files


def test_the_full_history_opens_from_the_overview(window, tmp_path, monkeypatch):
    v, p = _folder(tmp_path)
    runlog.append(tmp_path / "out" / "data", {"when": "2026-12-06T14:07:00", "freq": "0900", "state": "done"})
    shown = []
    monkeypatch.setattr(window.home, "_exec_dialog", lambda d: shown.append(d.rows()))
    window.home.open_folder(v)
    window.home.series_panel.history_button.click()
    assert shown == [1]
