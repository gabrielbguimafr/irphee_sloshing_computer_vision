"""Home: progress of the experiment (Configuration → Calibration → Processed n/N → Damping → Duffing)."""

import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from slosh.config import load_config
from slosh.gui import progress as P
from slosh.gui.scan import summarize

CONFIG = """
name = "t"
[paths]
video = "videos/exp_{freq}.mp4"
output_data = "out/data"
output_figures = "out/figures"
[tank]
width_mm = WIDTH
water_depth_mm = 400
[roi]
y_min = 1
y_max = 40
x_min = 1
x_max = 60
[roi_dots]
y_min = 41
y_max = 50
x_min = 1
x_max = 60
[runs]
freq    = ["0900", "0950"]
t_start = [1, 1]
t_end   = [2, 2]
"""


def _folder(tmp_path, width=500):
    v = tmp_path / "videos"
    v.mkdir(exist_ok=True)
    for name in ("exp_0900.mp4", "exp_0950.mp4", "exp_1000.mp4", "exp_1000d.mp4"):   # 1000: not in the runs
        (v / name).write_bytes(b"0")
    p = tmp_path / "t.toml"
    p.write_text(CONFIG.replace("WIDTH", str(width)), encoding="utf-8")
    (tmp_path / "out" / "data").mkdir(parents=True, exist_ok=True)
    return v, p


def _dat(path, rows=((0.0, 1.0),)):
    np.savetxt(path, np.array(rows, float))


def _states(steps):
    return [(s.name, s.state) for s in steps]


# ---------------------------------------------------------------- the steps (no Qt)
def test_no_configuration_yet(tmp_path):
    v, _p = _folder(tmp_path)
    steps = P.experiment_progress(summarize(v), None)
    assert _states(steps) == [("Configuration", "todo"), ("Calibration", "off"), ("Processing", "off"),
                              ("Damping", "off"), ("Duffing", "off")]
    assert "set-up guide" in steps[0].tip


def test_an_unreadable_configuration(tmp_path):
    v, p = _folder(tmp_path)
    steps = P.experiment_progress(summarize(v), p, None, "ConfigError: bad")
    assert steps[0].state == "partial" and "cannot be read" in steps[0].text and "bad" in steps[0].tip
    assert all(s.state == "off" for s in steps[1:])


def test_an_incomplete_configuration_cannot_be_calibrated(tmp_path):
    v, p = _folder(tmp_path, width=0)
    steps = P.experiment_progress(summarize(v), p, load_config(p))
    assert steps[0].state == "partial" and "tank width" in steps[0].tip
    assert steps[1].state == "off"


def test_the_steps_follow_what_is_on_disk(tmp_path, monkeypatch):
    v, p = _folder(tmp_path)
    data = tmp_path / "out" / "data"
    s = summarize(v)
    steps = P.experiment_progress(s, p, load_config(p))
    assert _states(steps) == [("Configuration", "done"), ("Calibration", "todo"), ("Processing", "todo"),
                              ("Damping", "todo"), ("Duffing", "off")]
    assert steps[2].text == "Processed 0/2"
    assert "0900, 0950" in steps[2].tip and "1 video of videos not in the configuration: 1000" in steps[2].tip
    assert "exp_1000d.mp4" in steps[3].tip

    monkeypatch.setattr("slosh.calibration.load_for_config",
                        lambda cfg, log=None: SimpleNamespace(source="calibration.json", px_to_mm=0.43))
    _dat(data / "cm_x_0900.dat")
    steps = P.experiment_progress(s, p, load_config(p))
    assert steps[1].state == "done" and steps[1].text == "Calibration ✓" and "0.430000" in steps[1].tip
    assert (steps[2].text, steps[2].state) == ("Processed 1/2", "partial")

    _dat(data / "cm_x_0950.dat")
    _dat(data / "cm_x_1000d.dat")                    # the free-decay video, processed on the Damping page
    _dat(data / "response_cm_x.dat")
    steps = P.experiment_progress(s, p, load_config(p))
    assert (steps[2].text, steps[2].state) == ("Processed 2/2 ✓", "done")
    assert steps[3].state == "partial" and "save the tables" in steps[3].text
    assert steps[4].state == "todo"

    _dat(data / "damping_decay.dat")
    _dat(data / "duffing_fit.dat", [[0.0123, 0.0011, 1, 1, 1, 1, 1, 9]])
    steps = P.experiment_progress(s, p, load_config(p))
    assert steps[3].state == "done" and steps[4].state == "done" and "ε = 0.0123 ± 0.0011" in steps[4].tip


def test_a_calibration_made_for_other_rois(tmp_path, monkeypatch):
    v, p = _folder(tmp_path)

    def bad(cfg, log=None):
        raise ValueError("dots ROI differs")
    monkeypatch.setattr("slosh.calibration.load_for_config", bad)
    step = P.experiment_progress(summarize(v), p, load_config(p))[1]
    assert step.state == "partial" and step.text == "Calibration: redo" and "dots ROI differs" in step.tip


# ---------------------------------------------------------------- on Home
pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="module")
def app():
    QSettings.setDefaultFormat(QSettings.IniFormat)
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    path = str(tmp_path / "cfg.ini")
    f = lambda: QSettings(path, QSettings.IniFormat)  # noqa: E731
    for mod in ("home", "theme", "processing"):
        monkeypatch.setattr(f"slosh.gui.{mod}._settings", f)
    monkeypatch.setenv("SLOSH_HOME", str(tmp_path / "ws"))
    from slosh.gui.main_window import MainWindow
    w = MainWindow()
    yield w
    w.close()


def test_the_strip_on_home_leads_to_each_page(window, tmp_path):
    v, p = _folder(tmp_path)
    home = window.home
    home.open_folder(v)
    assert not home.progress_bar.isHidden() and home.progress_config == p
    texts = [b.text() for b in home.progress_buttons()]
    assert texts == ["Configuration ✓", "Calibration", "Processed 0/2", "Damping", "Duffing"]
    assert [b.property("state") for b in home.progress_buttons()] == ["done", "todo", "todo", "todo", "off"]

    buttons = home.progress_buttons()
    buttons[2].click()
    assert window.pages.currentWidget() is window.processing and Path(window.processing.cfg_path) == p
    buttons[0].click()
    assert window.pages.currentWidget() is window.configuration and Path(window.configuration.doc.path) == p
    buttons[1].click()
    assert window.pages.currentWidget() is window.calibration and Path(window.calibration.cfg_path) == p
    buttons[4].click()
    assert window.pages.currentWidget() is window.duffing


def test_new_results_update_the_strip_and_the_sidebar_right_away(window, tmp_path):
    """The sidebar shows the steps on every page (item 57): a result saved while Processing is shown
    updates the strip of Home and the sidebar at once."""
    v, p = _folder(tmp_path)
    window.home.open_folder(v)
    window.show_step("Processing")
    assert window.sidebar_state("Processing") == "todo"
    _dat(tmp_path / "out" / "data" / "cm_x_0900.dat")
    window.processing.results_saved.emit(str(tmp_path / "out" / "data"), "exp_0900", "0900")
    assert window.home.progress_buttons()[2].text() == "Processed 1/2"
    row = window.sidebar.item(3)
    assert row.text() == "Processing 1/2  ⚠" and window.sidebar_state("Processing") == "partial"
    assert "Not processed yet: 0950" in row.toolTip()
    assert window.sidebar.item(0).text() == "Home" and window.sidebar_state("Home") is None


def test_without_configuration_the_first_step_starts_the_guide(window, tmp_path, monkeypatch):
    v = tmp_path / "other"
    v.mkdir()
    (v / "exp_0900.mp4").write_bytes(b"0")
    started = []
    monkeypatch.setattr(window, "start_new_config", lambda folder, codes=None: started.append(folder))
    window.home.open_folder(v)
    assert window.home.progress_config is None
    window.home.progress_buttons()[0].click()
    assert started == [v]


def test_a_folder_without_videos_has_no_strip(window, tmp_path):
    (tmp_path / "empty").mkdir()
    window.home.open_folder(tmp_path / "empty")
    assert window.home.progress_bar.isHidden() and window.home.progress_steps == []


# ---------------------------------------------------------------- Config / Result columns (item 37)
def test_status_of_each_video(tmp_path):
    from slosh.gui.scan import list_folder
    v, p = _folder(tmp_path)
    entries = {e.name: e for e in list_folder(v)}
    cfg = load_config(p)
    _dat(tmp_path / "out" / "data" / "cm_x_0900.dat")
    st = {n: P.video_status(e, p, cfg) for n, e in entries.items()}
    assert (st["exp_0900.mp4"].config, st["exp_0900.mp4"].config_state) == ("✓", "done")
    assert st["exp_0900.mp4"].result_time is not None and st["exp_0900.mp4"].result.startswith("20")
    assert (st["exp_0950.mp4"].config, st["exp_0950.mp4"].result) == ("✓", "—")
    assert (st["exp_1000.mp4"].config, st["exp_1000.mp4"].config_state) == ("not in config", "partial")
    assert st["exp_1000d.mp4"].config == "✓" and "Damping" in st["exp_1000d.mp4"].config_tip
    no_cfg = P.video_status(entries["exp_0900.mp4"], None, None)
    assert (no_cfg.config, no_cfg.result) == ("—", "—") and "No configuration" in no_cfg.config_tip


def test_a_row_that_is_not_a_video_has_no_status(tmp_path):
    from slosh.gui.scan import classify
    _v, p = _folder(tmp_path)
    assert P.video_status(classify(p), p, load_config(p)) is None                    # the .toml itself
    assert P.video_status(classify(tmp_path / "out"), p, load_config(p)) is None     # a folder


def test_the_table_shows_the_columns_and_follows_new_results(window, tmp_path):
    from slosh.gui.home import COL_CONFIG, COL_RESULT, COLUMNS
    v, _p = _folder(tmp_path)
    home = window.home
    home.open_folder(v)
    assert (COLUMNS[COL_CONFIG], COLUMNS[COL_RESULT]) == ("Config", "Result")
    assert home.video_status_text("exp_0900.mp4") == ("✓", "—")
    assert home.video_status_text("exp_1000.mp4") == ("not in config", "—")
    assert home.video_status_text("exp_1000d.mp4") == ("✓", "—")
    _dat(tmp_path / "out" / "data" / "cm_x_0900.dat")
    window.processing.results_saved.emit(str(tmp_path / "out" / "data"), "exp_0900", "0900")
    from PySide6.QtGui import QShowEvent
    home.showEvent(QShowEvent())
    assert home.video_status_text("exp_0900.mp4")[1].startswith("20")
    home.table.sortByColumn(COL_RESULT, home.table.horizontalHeader().sortIndicatorOrder())   # sorting works


def test_without_configuration_the_videos_show_a_dash(window, tmp_path):
    v = tmp_path / "other"
    v.mkdir()
    (v / "exp_0900.mp4").write_bytes(b"0")
    window.home.open_folder(v)
    assert window.home.video_status_text("exp_0900.mp4") == ("—", "—")
