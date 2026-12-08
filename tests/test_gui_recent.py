"""Welcome card: recent folders with videos, processed x/y and last opening (item 40)."""

import os
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from slosh.gui.recent import FolderDigest, digest_text, digest_tip, dump_digests, load_digests, when

NOW = datetime(2026, 12, 1, 15, 0).timestamp()


def test_when():
    assert when(datetime(2026, 12, 1, 9, 5).timestamp(), NOW) == "today 09:05"
    assert when(datetime(2026, 11, 30, 23, 59).timestamp(), NOW) == "yesterday 23:59"
    assert when(datetime(2026, 11, 27, 10, 0).timestamp(), NOW) == "4 days ago"
    assert when(datetime(2026, 10, 2, 10, 0).timestamp(), NOW) == "2026-10-02"
    assert when(None, NOW) == ""


def test_the_line_under_a_folder():
    opened = datetime(2026, 12, 1, 14, 2).timestamp()
    assert digest_text(FolderDigest(18, 1, 18, 18, "c.toml", opened), NOW) == \
        "18 videos + free decay  ·  processed 18/18 ✓  ·  opened today 14:02"
    assert digest_text(FolderDigest(1, 0, 0, 1), NOW) == "1 video  ·  processed 0/1"
    assert digest_text(FolderDigest(5, 2), NOW) == "5 videos + 2 free decays  ·  no configuration yet"
    assert digest_text(FolderDigest(), NOW) == "no videos"
    assert digest_text(None, NOW) == "not opened with this version yet"
    assert "Read today 15:00" in digest_tip("C:/x", FolderDigest(1, checked=NOW, config="c.toml"), NOW)


def test_stored_as_json_only_for_the_recent_folders():
    text = dump_digests({"a": FolderDigest(3), "gone": FolderDigest(1)}, keep=["a"])
    back = load_digests(text)
    assert list(back) == ["a"] and back["a"].videos == 3
    assert load_digests("not json") == {} and load_digests(None) == {}
    assert load_digests('{"a": {"videos": 2, "unknown": 1}}')["a"].videos == 2      # newer / older versions


# ---------------------------------------------------------------- on Home
pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

CONFIG = """
name = "t"
[paths]
video = "videos/exp_{freq}.mp4"
output_data = "out/data"
output_figures = "out/figures"
[tank]
width_mm = 500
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


@pytest.fixture(scope="module")
def app():
    QSettings.setDefaultFormat(QSettings.IniFormat)
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def settings(app, tmp_path, monkeypatch):
    path = str(tmp_path / "cfg.ini")
    f = lambda: QSettings(path, QSettings.IniFormat)  # noqa: E731
    for mod in ("home", "processing"):
        monkeypatch.setattr(f"slosh.gui.{mod}._settings", f)
    monkeypatch.setenv("SLOSH_HOME", str(tmp_path / "ws"))
    return f


def _experiment(tmp_path):
    v = tmp_path / "videos"
    v.mkdir()
    for n in ("exp_0900.mp4", "exp_0950.mp4", "exp_1000d.mp4"):
        (v / n).write_bytes(b"0")
    (tmp_path / "t.toml").write_text(CONFIG, encoding="utf-8")
    (tmp_path / "out" / "data").mkdir(parents=True)
    np.savetxt(tmp_path / "out" / "data" / "cm_x_0900.dat", [[0.0, 1.0]])
    return v


def _line(home, folder):
    from slosh.gui.home import ROLE_DIGEST
    for i in range(home.recent_list.count()):
        it = home.recent_list.item(i)
        if it.data(0x0100) == str(folder):          # Qt.UserRole
            return it.data(ROLE_DIGEST)
    raise KeyError(folder)


def test_a_folder_opened_shows_its_summary_on_the_welcome_card(settings, tmp_path):
    from slosh.gui.home import HomePage, folder_digests
    v = _experiment(tmp_path)
    h = HomePage()
    t0 = time.time()
    h.open_folder(v)
    d = folder_digests()[str(v)]
    assert (d.videos, d.decays, d.done, d.total, d.config) == (2, 1, 1, 2, "t.toml") and d.opened >= t0 - 1
    h.close()
    h = HomePage()                                   # next start of the program: read from the settings
    line = _line(h, v)
    assert line.startswith("2 videos + free decay  ·  processed 1/2  ·  opened today ")
    assert "t.toml" in h.recent_list.item(0).toolTip()
    h.close()


def test_a_result_saved_while_the_folder_is_shown_updates_it(settings, tmp_path):
    from slosh.gui.home import HomePage, folder_digests
    v = _experiment(tmp_path)
    h = HomePage()
    h.show()
    h.open_folder(v)
    np.savetxt(tmp_path / "out" / "data" / "cm_x_0950.dat", [[0.0, 1.0]])
    h.update_progress()                              # what results_saved calls
    assert (folder_digests()[str(v)].done, folder_digests()[str(v)].total) == (2, 2)
    h.close()


def test_sub_folders_browsed_are_not_stored(settings, tmp_path):
    from slosh.gui.home import HomePage, folder_digests
    v = _experiment(tmp_path)
    (v / "dados").mkdir()
    h = HomePage()
    h.open_folder(v)
    h.navigate(v / "dados")
    assert list(folder_digests()) == [str(v)]
    h.close()


def test_a_folder_of_an_earlier_version_has_no_summary_yet(settings, tmp_path):
    from slosh.gui.home import HomePage
    v = _experiment(tmp_path)
    settings().setValue("recent_folders", [str(v)])
    h = HomePage()
    assert _line(h, v) == "not opened with this version yet"
    h.close()


def test_the_list_is_drawn_with_two_lines(settings, tmp_path):
    from slosh.gui.home import HomePage
    v = _experiment(tmp_path)
    h = HomePage()
    h.open_folder(v)
    h._fill_recent()
    h.stack.setCurrentIndex(0)
    h.resize(900, 600)
    h.show()
    QApplication.processEvents()
    rect = h.recent_list.visualItemRect(h.recent_list.item(0))
    fm = h.recent_list.fontMetrics()
    assert rect.height() >= 2 * fm.height()
    assert not h.grab().isNull()                     # the delegate paints without error
    h.close()
    assert Path(v).is_dir()


def test_the_welcome_card_says_to_open_the_folder_of_the_videos(settings, tmp_path, monkeypatch):
    from slosh.gui import home as home_mod
    from slosh.gui.home import HomePage
    v = _experiment(tmp_path)
    h = HomePage()
    assert "open the folder of the videos" in h.start_title.text()
    assert ".avi" in h.start_text.text() and "drop the folder" in h.start_text.text()
    assert h.open_button.text() == "Open the videos folder…"
    asked = []

    def pick(parent, title, start):
        asked.append(title)
        return str(v)

    monkeypatch.setattr(home_mod.QFileDialog, "getExistingDirectory", staticmethod(pick))
    h.open_button.click()                            # the button opens the folder chosen
    assert asked and "videos" in asked[0]
    assert h.current is not None and h.current == v
    h.close()
