"""Home: videos outside <prefix>_<freq>.mp4 — warning, and renaming only after confirmation (item 42)."""

import os
from pathlib import Path

import pytest

from slosh.gui.naming import Pattern, check_new_name, misnamed_videos, rename_videos, series_pattern
from slosh.gui.scan import list_folder

SERIES = ("exp_0900.mp4", "exp_0950.mp4", "exp_1000d.mp4")


def _folder(tmp_path, *names):
    v = tmp_path / "videos"
    v.mkdir(exist_ok=True)
    for n in SERIES + names:
        (v / n).write_bytes(b"0")
    return v


def _check(v, cfg_pattern=None):
    items = list_folder(v)
    pat = series_pattern([e for e in items if e.kind == "video_freq"], cfg_pattern, "t.toml")
    return pat, {m.name: m for m in misnamed_videos(items, pat)}


# ---------------------------------------------------------------- no Qt
def test_the_pattern_of_the_series(tmp_path):
    v = _folder(tmp_path)
    pat, bad = _check(v)
    assert pat == Pattern("exp_", ".mp4", "the names of the other videos") and bad == {}
    pat, _ = _check(v, "videos/exp_{freq}.mp4")
    assert pat.text == "exp_{freq}.mp4" and "t.toml" in pat.source
    assert series_pattern([], None) is None


def test_names_written_another_way_get_a_proposal(tmp_path):
    v = _folder(tmp_path, "exp-0970.mp4", "exp_0.98.mp4", "exp_1,05.mp4", "exp_1010D.mp4", "exp0940.mp4",
                "old_0920.mp4", "exp_960.mp4")
    _pat, bad = _check(v)
    proposed = {n: (m.suggestion, m.sure) for n, m in bad.items()}
    assert proposed == {
        "exp-0970.mp4": ("exp_0970.mp4", True),
        "exp_0.98.mp4": ("exp_0980.mp4", True),
        "exp_1,05.mp4": ("exp_1050.mp4", True),
        "exp_1010D.mp4": ("exp_1010d.mp4", True),        # free decay: d in lower case
        "exp0940.mp4": ("exp_0940.mp4", True),
        "old_0920.mp4": ("exp_0920.mp4", True),           # a code, but another prefix
        "exp_960.mp4": ("exp_0960.mp4", False),           # 3 digits: a guess, not ticked
    }
    assert "read as 0960" in bad["exp_960.mp4"].note


def test_no_proposal_when_it_is_not_safe(tmp_path):
    v = _folder(tmp_path, "exp_0900_2.mp4", "exp_0990 (1).mp4", "setup.mov", "exp_0930.avi", "exp_10_50.mp4",
                "a-0960.mp4", "b_960.mp4")
    _pat, bad = _check(v)
    assert bad["exp_0900_2.mp4"].suggestion is None and "already exists" in bad["exp_0900_2.mp4"].note
    assert bad["exp_0990 (1).mp4"].suggestion == "exp_0990.mp4" and not bad["exp_0990 (1).mp4"].sure
    assert bad["setup.mov"].suggestion is None and "only you know" in bad["setup.mov"].note
    assert bad["exp_0930.avi"].suggestion is None and "does not convert" in bad["exp_0930.avi"].note
    assert bad["exp_10_50.mp4"].suggestion is None
    # two videos would get the same name: neither is proposed
    assert bad["a-0960.mp4"].suggestion is None and bad["b_960.mp4"].suggestion is None
    assert "several videos" in bad["a-0960.mp4"].note


def test_a_new_name_is_checked(tmp_path):
    old = tmp_path / "exp-0970.mp4"
    pat = Pattern("exp_", ".mp4", "")
    taken = {"exp_0900.mp4"}
    assert check_new_name(old, "exp_0970.mp4", taken, pat) == ""
    assert "already exists" in check_new_name(old, "EXP_0900.mp4", taken, pat)
    assert "extension" in check_new_name(old, "exp_0970.avi", taken, pat)
    assert "outside" in check_new_name(old, "exp_970.mp4", taken, pat)
    assert "prefix" in check_new_name(old, "old_0970.mp4", taken, pat)
    assert "cannot contain" in check_new_name(old, "a/exp_0970.mp4", taken, pat)
    assert "stays outside" in check_new_name(tmp_path / "a.mov", "exp_0970.mov", taken, pat)
    assert check_new_name(old, "x_0970.mp4", taken, None) == ""          # no series: any prefix


def test_renaming_never_replaces_a_file(tmp_path):
    v = _folder(tmp_path, "exp-0970.mp4", "exp_0900_2.mp4", "b.mp4", "c.mp4")
    (v / "exp_0900_2.mp4").write_bytes(b"retake")
    done, errors = rename_videos(v, [("exp-0970.mp4", "exp_0970.mp4"), ("exp_0900_2.mp4", "exp_0900.mp4"),
                                     ("gone.mp4", "exp_0980.mp4"), ("b.mp4", "../b.mp4")])
    assert done == [("exp-0970.mp4", "exp_0970.mp4")]
    assert (v / "exp_0970.mp4").is_file() and not (v / "exp-0970.mp4").exists()
    assert (v / "exp_0900.mp4").read_bytes() == b"0" and (v / "exp_0900_2.mp4").read_bytes() == b"retake"
    assert len(errors) == 3 and any("already exists" in e for e in errors)
    # a chain: b → c while c → d (c first)
    done, errors = rename_videos(v, [("b.mp4", "c.mp4"), ("c.mp4", "d.mp4")])
    assert errors == [] and set(done) == {("b.mp4", "c.mp4"), ("c.mp4", "d.mp4")}
    # a change of case only
    (v / "x_1010D.mp4").write_bytes(b"0")
    assert rename_videos(v, [("x_1010D.mp4", "x_1010d.mp4")]) == ([("x_1010D.mp4", "x_1010d.mp4")], [])
    assert "x_1010d.mp4" in os.listdir(v)


# ---------------------------------------------------------------- on Home
pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="module")
def app():
    QSettings.setDefaultFormat(QSettings.IniFormat)
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def home(app, tmp_path, monkeypatch):
    path = str(tmp_path / "cfg.ini")
    f = lambda: QSettings(path, QSettings.IniFormat)  # noqa: E731
    for mod in ("home", "processing"):
        monkeypatch.setattr(f"slosh.gui.{mod}._settings", f)
    monkeypatch.setenv("SLOSH_HOME", str(tmp_path / "ws"))
    from slosh.gui.home import HomePage
    h = HomePage()
    h.resize(1200, 700)
    h.show()
    yield h
    h.close()


def _entry(home, name):
    return next(e for e in home._items if e.name == name)


def test_home_warns_and_marks_the_videos(home, tmp_path):
    v = _folder(tmp_path, "exp-0970.mp4", "setup.mov")
    home.open_folder(v)
    assert not home.names_bar.isHidden()
    assert home.names_label.text().startswith("2 videos outside the pattern exp_{freq}.mp4")
    assert home.video_status_text("exp-0970.mp4")[0] == "name outside pattern"
    assert home.video_status_text("setup.mov")[0] == "name outside pattern"
    m = home.row_menu(_entry(home, "exp-0970.mp4"))
    assert "Rename to the pattern…" in [a.text() for a in m.actions()]
    assert "Rename to the pattern…" not in [a.text() for a in home.row_menu(_entry(home, "exp_0900.mp4")).actions()]


def test_a_folder_that_follows_the_pattern_has_no_warning(home, tmp_path):
    home.open_folder(_folder(tmp_path))
    assert home.names_bar.isHidden() and home.misnamed == []


def test_a_folder_without_a_series_only_warns_about_clear_cases(home, tmp_path):
    v = tmp_path / "clips"
    v.mkdir()
    (v / "holiday.mp4").write_bytes(b"0")
    home.open_folder(v)
    assert home.names_bar.isHidden()                      # just a video: not an experiment
    (v / "exp_0.96.mp4").write_bytes(b"0")
    home.refresh()
    assert [m.name for m in home.misnamed] == ["exp_0.96.mp4"]


def test_nothing_is_renamed_without_confirmation(home, tmp_path, monkeypatch):
    v = _folder(tmp_path, "exp-0970.mp4", "exp_960.mp4", "setup.mov")
    home.open_folder(v)
    seen = []

    def cancel(dlg):
        seen.append({dlg.misnamed[r].name: (dlg.new_name(r), dlg.is_ticked(r)) for r in range(len(dlg.misnamed))})
        return 0
    monkeypatch.setattr(home, "_exec_rename_dialog", cancel)
    home.open_rename()
    assert seen == [{"exp-0970.mp4": ("exp_0970.mp4", True), "exp_960.mp4": ("exp_0960.mp4", False),
                     "setup.mov": ("", False)}]
    assert sorted(os.listdir(v)) == sorted(SERIES + ("exp-0970.mp4", "exp_960.mp4", "setup.mov"))


def test_the_confirmed_names_are_renamed(home, tmp_path, monkeypatch):
    v = _folder(tmp_path, "exp-0970.mp4", "exp_960.mp4", "setup.mov")
    home.open_folder(v)
    changed = []
    home.folder_changed.connect(changed.append)

    def confirm(dlg):
        rows = {dlg.misnamed[r].name: r for r in range(len(dlg.misnamed))}
        dlg.set_ticked(rows["exp_960.mp4"], True)                  # the guess, accepted by the user
        dlg.set_new_name(rows["setup.mov"], "exp_0990.mov")        # a .mov in a series of .mp4
        assert "stays outside" in dlg.problem(rows["setup.mov"])
        assert not dlg.is_ticked(rows["setup.mov"])
        assert dlg.ok_button.text() == "Rename 2 videos" and dlg.ok_button.isEnabled()
        return 1
    monkeypatch.setattr(home, "_exec_rename_dialog", confirm)
    home.open_rename()
    assert {"exp_0970.mp4", "exp_0960.mp4", "setup.mov"} <= set(os.listdir(v))
    assert {"exp-0970.mp4", "exp_960.mp4"}.isdisjoint(os.listdir(v))
    assert [m.name for m in home.misnamed] == ["setup.mov"] and changed == [v]
    assert home.video_status_text("exp_0970.mp4")[0] != "name outside pattern"


def test_the_dialog_refuses_a_name_taken_by_another_row(home, tmp_path, monkeypatch):
    v = _folder(tmp_path, "exp-0970.mp4", "exp0980.mp4")
    home.open_folder(v)

    def check(dlg):
        rows = {dlg.misnamed[r].name: r for r in range(len(dlg.misnamed))}
        dlg.set_new_name(rows["exp0980.mp4"], "exp_0970.mp4")      # the new name of the other row
        assert "already exists" in dlg.problem(rows["exp0980.mp4"])
        assert dlg.pairs() == [("exp-0970.mp4", "exp_0970.mp4")]
        return 0
    monkeypatch.setattr(home, "_exec_rename_dialog", check)
    home.open_rename()


def test_a_rename_that_fails_is_reported(home, tmp_path, monkeypatch):
    v = _folder(tmp_path, "exp-0970.mp4")
    home.open_folder(v)
    errors = []
    monkeypatch.setattr(home, "_exec_rename_dialog", lambda dlg: 1)
    monkeypatch.setattr(home, "_show_errors", errors.append)
    monkeypatch.setattr("slosh.gui.home.rename_videos", lambda folder, pairs: ([], ["exp-0970.mp4: in use"]))
    home.open_rename()
    assert errors and "in use" in errors[0] and Path(v / "exp-0970.mp4").exists()
