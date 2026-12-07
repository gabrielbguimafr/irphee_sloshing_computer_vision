"""Home → Videos tab: the videos as pictures (first frame), with Ω and their state (gui.thumbs)."""

import os

import cv2
import numpy as np
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from test_gui_progress import CONFIG, _dat  # noqa: E402

from slosh import runlog  # noqa: E402
from slosh.gui import thumbs  # noqa: E402


def _video(path, color, w=96, h=160, n=4):
    """A small portrait video (MJPG .avi) of one colour."""
    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 30.0, (w, h))
    for _ in range(n):
        vw.write(np.full((h, w, 3), color, np.uint8))
    vw.release()


def _series(tmp_path):
    v = tmp_path / "videos"
    v.mkdir()
    _video(v / "exp_0900.avi", (0, 200, 255))
    _video(v / "exp_0950.avi", (255, 0, 0))
    (v / "exp_1000.avi").write_bytes(b"not a video")            # not in the runs, and unreadable
    _video(v / "exp_1000d.avi", (0, 255, 0))
    p = tmp_path / "t.toml"
    p.write_text(CONFIG.replace("WIDTH", "500").replace("exp_{freq}.mp4", "exp_{freq}.avi"), encoding="utf-8")
    (tmp_path / "out" / "data").mkdir(parents=True)
    return v, p


@pytest.fixture(autouse=True)
def thumb_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("SLOSH_THUMBS", str(tmp_path / "thumbs"))     # never the user's cache


def test_a_picture_is_made_once_and_follows_the_file(tmp_path):
    v, _p = _series(tmp_path)
    video = v / "exp_0900.avi"
    assert thumbs.cached(video) is None
    pic = thumbs.make_thumb(video)
    assert pic.parent == tmp_path / "thumbs" and thumbs.cached(video) == pic
    img = cv2.imread(str(pic))
    assert img.shape[1] == thumbs.WIDTH and img.shape[0] == round(160 * thumbs.WIDTH / 96)    # portrait kept
    assert abs(int(img[50, 50, 2]) - 255) < 30                       # the colour of the video (BGR)
    os.utime(video, (1_000_000_000, 1_000_000_000))                  # the video changes: a new picture
    assert thumbs.cached(video) is None
    with pytest.raises(Exception):
        thumbs.make_thumb(v / "exp_1000.avi")
    assert thumbs.thumb_path(v / "missing.avi") is None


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
    w.home.lab_configs = lambda: []
    w.home.wait_lab()
    w.show()
    yield w
    w.home.wait_thumbs()
    w.close()


def test_the_videos_tab(window, tmp_path, monkeypatch):
    v, p = _series(tmp_path)
    data = tmp_path / "out" / "data"
    _dat(data / "cm_x_0900.dat")
    runlog.append(data, {"when": "2026-12-06T14:07:00", "freq": "0900", "state": "done",
                         "warnings": ["a dot rebuilt from the other in 9 %"]})
    home = window.home
    home.open_folder(v)
    grid = home.grid
    names = [grid.item(k).data(0x0100).name for k in range(grid.count())]
    assert names == ["exp_0900.avi", "exp_0950.avi", "exp_1000.avi", "exp_1000d.avi"]   # by Ω, decay last
    assert not home._thumb_jobs                                       # nothing decoded before the tab is shown
    home.tabs.setCurrentIndex(1)
    assert home.wait_thumbs()
    texts = [grid.item(k).text() for k in range(grid.count())]
    assert texts == ["0900 · Ω 0.900  ⚠", "0950 · Ω 0.950  ○", "1000 · Ω 1.000  ⚠", "1000d · free decay"]
    assert "quality warnings" in grid.item(0).toolTip() and "not in the configuration" in grid.item(2).toolTip()
    assert grid.item(0).data(0x0100 + 3) and not grid.item(2).data(0x0100 + 3)   # 1000: could not be read
    assert grid.iconSize().height() > grid.iconSize().width()        # portrait videos: tall tiles

    grid.item(1).setSelected(True)                                    # the tiles chosen are the rows chosen
    assert home.selected_codes() == ["0950"] and "exp_0950" in home.process_button.text()
    menus = []
    monkeypatch.setattr(home, "_exec_menu", lambda m, where: menus.append([a.text() for a in m.actions()]))
    home._grid_menu(grid.visualItemRect(grid.item(0)).center())
    assert menus and any(t.startswith("Process") for t in menus[0]) and home.selected_codes() == ["0900"]

    home.refresh()                                                    # opened again: the pictures from the cache
    assert grid.item(0).data(0x0100 + 3) and not home._thumb_jobs
