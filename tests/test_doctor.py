"""slosh doctor: installation, folders and configurations."""

import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from slosh import doctor as D

EXAMPLE = Path(__file__).parents[1] / "configs" / "example_064_4000.toml"


@pytest.fixture(autouse=True)
def workspace(monkeypatch, tmp_path):
    monkeypatch.setenv("SLOSH_HOME", str(tmp_path / "ws"))
    return tmp_path / "ws"


def _by_name(report, section_part, name):
    return next(c for c in report.checks if section_part in c.section and c.name == name)


def _config(tmp_path, video_size=None, out="../out"):
    """The example configuration with its videos in tmp_path/videos (one tiny one when ``video_size``)."""
    vids = tmp_path / "videos"
    vids.mkdir(exist_ok=True)
    if video_size:
        w, h = video_size
        vw = cv2.VideoWriter(str(vids / "t_0900.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 30, (w, h))
        for _ in range(5):
            vw.write(np.full((h, w, 3), 128, np.uint8))
        vw.release()
    text = (EXAMPLE.read_text(encoding="utf-8")
            .replace('video = "../../0_64_por_cento/4000/064_4000_{freq}.mp4"', 'video = "../videos/t_{freq}.mp4"')
            .replace('output_data = "../results/064_4000/data"', f'output_data = "{out}/data"')
            .replace('output_figures = "../results/064_4000/figures"', f'output_figures = "{out}/figures"'))
    p = tmp_path / "configs" / "t.toml"
    p.parent.mkdir(exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def test_installation_of_this_environment_has_no_problem():
    r = D.Report()
    D.check_installation(r, gui=False)
    assert r.ok, r.text()
    assert {c.name for c in r.checks} >= {"Python", "numpy", "opencv-python-headless", "av", "OpenCV video backend"}


def test_folders_are_created(workspace):
    r = D.Report()
    D.check_folders(r)
    assert (workspace / "configs").is_dir() and (workspace / "results").is_dir()
    assert _by_name(r, "Folders", "workspace results/").status == D.OK
    assert "created now" in _by_name(r, "Folders", "workspace configs/").detail


def test_config_without_videos_nor_calibration(tmp_path):
    r = D.Report()
    D.check_config(r, _config(tmp_path))
    assert _by_name(r, "t.toml", "file").status == D.OK
    assert _by_name(r, "t.toml", "videos").status == D.FAIL
    assert _by_name(r, "t.toml", "calibration").status == D.FAIL
    res = _by_name(r, "t.toml", "result folders")
    assert res.status == D.OK and (tmp_path / "out" / "data").is_dir()        # created


def test_video_decoded_and_rois_checked(tmp_path):
    r = D.Report()
    D.check_config(r, _config(tmp_path, video_size=(320, 240)))
    videos = _by_name(r, "t.toml", "videos")
    assert videos.status == D.WARN and "1 of 18" in videos.detail             # the other 17 are missing
    assert _by_name(r, "t.toml", "first frame").status == D.OK
    rois = _by_name(r, "t.toml", "ROIs inside the frame")
    assert rois.status == D.FAIL and "surface ROI" in rois.detail             # 4K ROIs in a 320×240 video


def test_broken_config_and_unwritable_results(tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text("name = [", encoding="utf-8")
    r = D.Report()
    D.check_config(r, bad)
    assert _by_name(r, "bad.toml", "file").status == D.FAIL and len(r.checks) == 1

    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    r = D.Report()
    D.check_config(r, _config(tmp_path, out=blocker.as_posix()))
    assert _by_name(r, "t.toml", "result folders").status == D.FAIL


def test_run_without_configs_warns_and_cli_exit_code(tmp_path, capsys):
    r = D.run(read_video=False, gui=False)
    assert _by_name(r, "Configurations", "library").status == D.WARN
    from slosh.cli import main
    assert main(["doctor", str(_config(tmp_path)), "--no-video"]) == 1        # no video, no calibration
    out = capsys.readouterr().out
    assert "✗ videos" in out and "problem(s)" in out


def test_dialog(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    ini = str(tmp_path / "s.ini")
    monkeypatch.setattr("slosh.gui.processing._settings", lambda: QSettings(ini, QSettings.IniFormat))
    from slosh.gui.doctor_dialog import DoctorDialog
    d = DoctorDialog(_config(tmp_path))
    d._thread.wait(60000)
    app.processEvents()
    assert d.report is not None and d.tree.topLevelItemCount() >= 3
    assert "problem" in d.summary.text()
    d.copy()
    assert "✗ videos" in QApplication.clipboard().text()
    d.accept()
