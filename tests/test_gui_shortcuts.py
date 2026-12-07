"""Home → the shortcuts of a series (idea 4): on each card of the start page (⋯) and on the Overview
of a series — process what is left / out of date, the summary of the last run, export the figures,
a new series from this one (gui.lab_data.shortcuts, gui.series_export, runlog.last_run)."""

import os
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QInputDialog  # noqa: E402

from test_gui_lab import _series  # noqa: E402
from test_gui_progress import _dat  # noqa: E402

from slosh import runlog  # noqa: E402
from slosh.gui.lab_data import lab_overview, series_card, shortcuts  # noqa: E402
from slosh.gui.summary import headline, history_rows  # noqa: E402


# ------------------------------------------------------------------ the data (no Qt)
def test_the_lines_of_the_last_run(monkeypatch):
    monkeypatch.delenv(runlog.RUN_ENV, raising=False)
    old = [{"when": "2026-12-01T09:00:00", "freq": "0900"},                       # before the ids: by time
           {"when": "2026-12-01T14:00:00", "freq": "0900"},
           {"when": "2026-12-01T14:20:00", "freq": "0950"}]
    assert [e["when"][11:16] for e in runlog.last_run(old)] == ["14:00", "14:20"]
    rid = runlog.new_run()
    assert os.environ[runlog.RUN_ENV] == rid
    new = old + [{"when": "2026-12-02T10:00:00", "run": "a", "freq": "0900"},
                 {"when": "2026-12-02T10:05:00", "run": "b", "freq": "0950"},
                 {"when": "2026-12-02T10:09:00", "run": "b", "freq": "1000"}]
    assert [e["freq"] for e in runlog.last_run(new)] == ["0950", "1000"]
    assert runlog.last_run([]) == []


def test_a_line_of_the_history_records_its_run(tmp_path, monkeypatch):
    from slosh.config import load_config
    p = _series(tmp_path, "deep", 400)
    monkeypatch.setenv(runlog.RUN_ENV, "R1")
    e = runlog.record_failed(load_config(p), "0900", "FileNotFoundError: x")
    assert e["run"] == "R1" and runlog.read(tmp_path / "out" / "data")[-1]["run"] == "R1"


def test_the_summary_table_from_the_history():
    rows = history_rows([
        {"freq": "0900", "state": "done", "video": {"path": "/v/exp_0900.mp4"}, "time_s": 61.4,
         "results": {"x_hat_pct": 1.234, "err_x_hat_pct": 0.05, "phase_deg": -12.0}, "warnings": ["w"]},
        {"freq": "0950", "state": "failed", "error": "FileNotFoundError: gone"}])
    assert rows[0]["video"] == "exp_0900.mp4" and rows[0]["x_hat"] == "1.23 ± 0.05" and rows[0]["time"] == "61"
    assert rows[0]["notes"] == ["w"] and rows[1]["notes"] == ["error: FileNotFoundError: gone"]
    assert headline(rows) == "1 done · 1 failed · 1 with warnings"


def test_the_shortcuts_follow_what_the_series_has(tmp_path):
    fresh = series_card(_series(tmp_path / "a", "new", 90))
    keys = [k for k, _t, _tip in shortcuts(fresh)]
    assert keys == ["open", "process_left", "new_series", "folder"]     # nothing processed yet
    assert dict((k, t) for k, t, _ in shortcuts(fresh))["process_left"] == "Process the 2 videos left…"
    p = _series(tmp_path / "b", "deep", 400, results=True)
    _dat(tmp_path / "b" / "out" / "data" / "response_phase.dat", [(0.9, -10.0, 1.0), (0.95, -100.0, 1.0)])
    card = series_card(p)
    keys = [k for k, _t, _tip in shortcuts(card)]
    assert keys == ["open", "results", "process_left", "last_run", "history", "export", "new_series", "folder"]
    here = [k for k, _t, _tip in shortcuts(card, here=True)]
    assert "open" not in here and "history" not in here and "export" in here


# ------------------------------------------------------------------ the pages
@pytest.fixture(scope="module")
def app():
    QSettings.setDefaultFormat(QSettings.IniFormat)
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    path = str(tmp_path / "cfg.ini")
    f = lambda: QSettings(path, QSettings.IniFormat)  # noqa: E731
    for mod in ("home", "theme", "processing", "main_window", "figure_export"):
        monkeypatch.setattr(f"slosh.gui.{mod}._settings", f)
    monkeypatch.setenv("SLOSH_HOME", str(tmp_path / "ws"))
    from slosh.gui.main_window import MainWindow
    w = MainWindow()
    w.home.wait_lab()
    yield w
    w.home.wait_lab()
    w.close()


def _with_results(tmp_path) -> Path:
    p = _series(tmp_path / "s", "deep", 400, results=True)
    data = tmp_path / "s" / "out" / "data"
    _dat(data / "response_phase.dat", [(0.90, -10.0, 1.0), (0.95, -120.0, 2.0)])
    runlog.append(data, {"when": "2026-12-06T14:00:00", "run": "R", "user": "u", "freq": "0900", "state": "done",
                         "results": {"x_hat_pct": 1.0}, "warnings": ["a dot rebuilt from the other in 9 %"]})
    runlog.append(data, {"when": "2026-12-06T14:03:00", "run": "R", "user": "u", "freq": "0950",
                         "state": "failed", "error": "FileNotFoundError: Could not open the video"})
    return p


def test_the_menu_of_a_card(window, tmp_path, monkeypatch):
    p = _with_results(tmp_path)
    home = window.home
    home.lab_panel.show_lab(lab_overview([p]))
    card = home.lab_panel.card_widgets()[0]
    menus = []
    monkeypatch.setattr(home.lab_panel, "_exec_menu", lambda m, where: menus.append(m))
    card.more_button.click()
    texts = [a.text() for a in menus[0].actions() if not a.isSeparator()]
    assert texts[:2] == ["Open the series", "Show in Results"] and "Summary of the last run…" in texts
    shown = []
    monkeypatch.setattr(home, "_show_dialog", lambda d: shown.append(d))
    next(a for a in menus[0].actions() if a.data() == "last_run").trigger()
    dlg = shown[0]
    assert [r["freq"] for r in dlg.rows] == ["0900", "0950"] and not dlg.again.isVisibleTo(dlg)
    dlg.results_button.click()                                       # Show in Results
    assert window.current_page_key() == "results"
    dlg.deleteLater()

    menus.clear()
    ticked = []
    monkeypatch.setattr(home, "tick_requested", type("S", (), {"emit": lambda *a: ticked.append(a)})())
    home.do_shortcut(home.lab_panel.lab.series[0], "process_left")
    assert ticked and list(ticked[0][-1]) == ["0950"]


def test_the_shortcuts_of_the_overview(window, tmp_path, monkeypatch):
    p = _with_results(tmp_path)
    home = window.home
    home.open_folder(tmp_path / "s" / "videos")
    buttons = home.series_panel.shortcut_buttons()
    assert list(buttons) == ["results", "last_run", "export", "new_series", "folder"]

    opened = []
    monkeypatch.setattr(home, "_open_url", lambda url: opened.append(url.toLocalFile()))
    buttons["folder"].click()
    assert Path(opened[0]) == tmp_path / "s" / "out" / "data"

    # Export the figures…: the style of Save figure, then a folder; every response curve saved
    out = tmp_path / "figs"
    monkeypatch.setattr(home, "_exec_dialog", lambda d: 1)
    monkeypatch.setattr(home, "_ask_folder", lambda title, start: str(out))
    buttons["export"].click()
    names = sorted(f.name for f in out.iterdir())
    assert names == ["deep_cm_x.pdf", "deep_phase.pdf"] or names == ["deep_cm_x.png", "deep_phase.png"] or \
        all(n.startswith("deep_") for n in names) and len(names) == 2

    # New series from this one…: the folder of the new videos, then the Configuration page with the base chosen
    new = tmp_path / "new" / "videos"
    new.mkdir(parents=True)
    for f in ("0900", "1000"):
        (new / f"exp_{f}.mp4").write_bytes(b"0")
    monkeypatch.setattr(home, "_ask_folder", lambda title, start: str(new))
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("shallow", True))
    buttons["new_series"].click()
    assert window.current_page_key() == "configuration"
    bar = window.configuration.series_bar
    assert bar.isVisibleTo(window.configuration) and Path(bar.base_box.currentData()).resolve() == p.resolve()
    assert bar.depth.value() == 400
    assert not window.guide.isVisible()                                # the bar instead of the guide
    bar.depth.setValue(115)
    bar.copy_button.click()
    v = window.configuration._collect_fields()
    assert v["tank"]["water_depth_mm"] == 115 and v[""]["name"] == "shallow"
    monkeypatch.setattr(window.configuration, "_confirm_discard", lambda: True)    # closing: not saved
