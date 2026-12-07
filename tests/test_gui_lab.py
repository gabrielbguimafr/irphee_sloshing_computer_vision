"""Home start page: every series of the laboratory (gui.lab_data, gui.lab_panel)."""

import os
from datetime import datetime
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from test_gui_progress import CONFIG, _dat  # noqa: E402

from slosh import runlog  # noqa: E402
from slosh.gui.lab_data import lab_overview, when_text  # noqa: E402


def _series(root: Path, name: str, depth: float, videos=True, results=False, when=None) -> Path:
    """A series: its videos (exp_0900, exp_0950) in root/videos, its results in root/out/data."""
    root.mkdir(parents=True, exist_ok=True)
    if videos:
        (root / "videos").mkdir(exist_ok=True)
        for f in ("0900", "0950"):
            (root / "videos" / f"exp_{f}.mp4").write_bytes(b"0")
    text = CONFIG.replace('name = "t"', f'name = "{name}"').replace("WIDTH", "500").replace(
        "water_depth_mm = 400", f"water_depth_mm = {depth}")
    p = root / f"{name}.toml"
    p.write_text(text, encoding="utf-8")
    data = root / "out" / "data"
    data.mkdir(parents=True, exist_ok=True)
    if results:
        _dat(data / "cm_x_0900.dat")
        _dat(data / "response_cm_x.dat", [(0.90, 1.0 + depth / 1000, 0.1), (0.95, 3.0, 0.1)])
        runlog.append(data, {"when": when or "2026-12-06T10:00:00", "user": "u", "freq": "0900", "state": "done",
                             "results": {"x_hat_pct": 1.0}})
    return p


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
    w.home.wait_lab()                                          # the one started with the window
    yield w
    w.home.wait_lab()
    w.close()


# ------------------------------------------------------------------ the data (no Qt)
def test_the_series_of_the_laboratory(tmp_path):
    a = _series(tmp_path / "a", "deep", 400, results=True, when="2026-12-01T10:00:00")
    b = _series(tmp_path / "b", "shallow", 115, results=True, when="2026-12-05T10:00:00")
    c = _series(tmp_path / "c", "new", 90)                               # videos, nothing processed
    gone = _series(tmp_path / "d", "elsewhere", 135, videos=False)       # neither videos nor results here
    dup = tmp_path / "a" / "copy.toml"                                   # the same results folder as a
    dup.write_text(a.read_text(encoding="utf-8").replace('name = "deep"', 'name = "copy"'), encoding="utf-8")
    lab = lab_overview([a, b, c, gone, dup])
    assert [s.name for s in lab.series] == ["shallow", "deep", "new"]     # the last worked on first
    deep = lab.series[1]
    assert (deep.done, deep.total, deep.depth_mm) == (1, 2, 400) and "cm_x" in deep.overview.curves
    assert lab.series[2].last == "" and lab.series[2].overview.next_text == "Calibrate the setup"
    assert [lab.todo[k][1].level for k in range(len(lab.todo))] == sorted(
        (i.level for _c, i in lab.todo), key=lambda x: x != "warn")       # warnings first
    assert [(c.name, e["when"]) for c, e in lab.activity] == [("shallow", "2026-12-05T10:00:00"),
                                                               ("deep", "2026-12-01T10:00:00")]


def test_when_text():
    now = datetime(2026, 12, 6, 15, 0)
    assert when_text("2026-12-06T14:05:00", now) == "today 14:05"
    assert when_text("2026-12-05T09:00:00", now) == "yesterday"
    assert when_text("2026-12-01T09:00:00", now) == "5 days ago"
    assert when_text("2026-10-01T09:00:00", now) == "2026-10-01"
    assert when_text("", now) == "never"


# ------------------------------------------------------------------ the page
def test_the_start_page_leads_to_each_series(window, tmp_path):
    a = _series(tmp_path / "a", "deep", 400, results=True, when="2026-12-01T10:00:00")
    b = _series(tmp_path / "b", "shallow", 115, results=True, when="2026-12-05T10:00:00")
    home = window.home
    home.lab_configs = lambda: [a, b]
    home.refresh_lab()
    assert home.wait_lab()
    panel = home.lab_panel
    cards = panel.card_widgets()
    assert [c.series.name for c in cards] == ["shallow", "deep"]
    assert panel.canvas.isVisibleTo(panel)                               # two curves: the depths compared

    panel.compare_requested.emit([(c.output, c.name) for c in panel.compared()])
    assert window.current_page_key() == "results" and window.results.current_view().key == "r_cm_x"
    assert sorted(s.label for s in window.results.sets) == ["deep", "shallow"]

    window.show_step("Home")
    panel.next_requested.emit(cards[1].series)                           # deep: calibrate the setup
    assert window.current_page_key() == "calibration"

    window.show_step("Home")
    deep = cards[1].series
    k = next(i for i, (c, it) in enumerate(panel.lab.todo) if c is deep and it.action == "tick")
    c, it = panel.lab.todo[k]
    panel.action.emit(c, it.action, it.codes)                            # Process them… on Processing
    assert window.current_page_key() == "processing"
    assert [j.state for j in window.processing.queue.jobs] == ["idle", "waiting"]   # 0950 not processed

    window.show_step("Home")
    panel.open_requested.emit(cards[0].series)                           # a card: its folder, on Overview
    assert home.stack.currentIndex() == 1 and home.current == tmp_path / "b" / "videos"
    assert home.tabs.currentIndex() == 0
    home.start_button.click()                                            # ‹ All series
    assert home.stack.currentIndex() == 0 and home.wait_lab()
