"""`slosh new` (a configuration from a folder of videos) and `slosh plan` (the shaker frequencies)."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from slosh.cli import main
from slosh.config import load_config
from slosh.newconfig import depth_from_prefix, find_series, new_config


def _videos(folder: Path, names, frames=60, fps=30):
    folder.mkdir(parents=True, exist_ok=True)
    for n in names:
        w = cv2.VideoWriter(str(folder / n), cv2.VideoWriter_fourcc(*"mp4v"), fps, (160, 120))
        for i in range(frames):
            w.write(np.full((120, 160, 3), (i * 3) % 255, np.uint8))
        w.release()


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """configs/ and results/ in tmp_path, never in the real workspace."""
    import slosh.paths as paths
    monkeypatch.setenv(paths.ENV_HOME, str(tmp_path / "ws"))
    return tmp_path / "ws"


def test_find_series_and_depth(tmp_path):
    _videos(tmp_path / "v", ["064_1150_0900.mp4", "064_1150_0950.mp4", "064_1150_1000d.mp4"], frames=3)
    (tmp_path / "v" / "notes.txt").write_text("x")
    s = find_series(tmp_path / "v")
    assert (s.prefix, s.ext, s.forced, s.decay) == ("064_1150", ".mp4", ["0900", "0950"], ["1000d"])
    assert find_series(tmp_path / "v" / "064_1150_0950.mp4").forced == ["0900", "0950"]   # one of its videos
    assert depth_from_prefix("064_1150") == 115 and depth_from_prefix("064_4000") == 400
    assert depth_from_prefix("serie_b") is None


def test_find_series_refuses_ambiguous_or_empty(tmp_path):
    _videos(tmp_path / "v", ["a_0900.mp4", "b_0900.mp4"], frames=3)
    with pytest.raises(ValueError, match="several series"):
        find_series(tmp_path / "v")
    assert find_series(tmp_path / "v", prefix="b").prefix == "b"
    (tmp_path / "empty").mkdir()
    with pytest.raises(ValueError, match="no video"):
        find_series(tmp_path / "empty")


def test_new_config_writes_a_valid_file(tmp_path, workspace):
    _videos(tmp_path / "v", ["064_1150_0900.mp4", "064_1150_0950.mp4", "064_1150_1000d.mp4"])
    out, notes = new_config(tmp_path / "v", tmp_path / "cfg", width_mm=500, roi=(20, 100, 5, 150),
                            roi_dots=(60, 80, 5, 150))
    assert out == tmp_path / "cfg" / "064_1150.toml"
    cfg = load_config(out)
    assert cfg.name == "064_1150" and cfg.water_depth_mm == 115 and cfg.tank_width_mm == 500
    assert [r.freq for r in cfg.runs] == ["0900", "0950"]
    assert all(r.video.is_file() for r in cfg.runs)
    assert cfg.runs[0].t_end == pytest.approx(2.0, abs=0.05)              # the whole video: 60 frames at 30 fps
    assert (cfg.roi.y0, cfg.roi.y1) == (19, 100)                          # 1-based in the file, 0-based inside
    assert any("water depth 115 mm" in n for n in notes) and any("1000d" in n for n in notes)
    assert not any("ROIs not set" in n for n in notes)
    with pytest.raises(FileExistsError):
        new_config(tmp_path / "v", tmp_path / "cfg")
    new_config(tmp_path / "v", tmp_path / "cfg", force=True, codes=["0950"], depth_mm=120)
    cfg = load_config(out)
    assert [r.freq for r in cfg.runs] == ["0950"] and cfg.water_depth_mm == 120


def test_new_config_rejects_unknown_runs_and_names(tmp_path, workspace):
    _videos(tmp_path / "v", ["s_0900.mp4"], frames=3)
    with pytest.raises(ValueError, match="no video for 0999"):
        new_config(tmp_path / "v", tmp_path / "cfg", codes=["0999"])
    out, _ = new_config(tmp_path / "v", tmp_path / "cfg", name="../../evil name")
    assert out.parent == tmp_path / "cfg" and ".." not in out.name and " " not in out.name


def test_cli_new_and_frame(tmp_path, workspace, capsys):
    _videos(tmp_path / "v", ["064_4000_0900.mp4", "064_4000_0960.mp4"])
    assert main(["new", str(tmp_path / "v"), "--out", str(tmp_path / "cfg"), "--width", "500", "--frame"]) == 0
    text = capsys.readouterr().out
    assert "Configuration written" in text and "Still to do" in text and "ROI" in text
    assert (tmp_path / "cfg" / "064_4000.toml").is_file()
    assert (tmp_path / "cfg" / "064_4000_frame.png").stat().st_size > 1000
    assert main(["new", str(tmp_path / "v"), "--out", str(tmp_path / "cfg")]) == 1     # exists: --force
    assert "already exists" in capsys.readouterr().out


def test_cli_plan(tmp_path, capsys):
    assert main(["plan", "0.90:0.05:1.0", "0.9525", "--width", "500", "--depth", "400",
                 "--prefix", "064_4000", "--csv", str(tmp_path / "p.csv")]) == 0
    text = capsys.readouterr().out
    assert "f1 = 1.2414 Hz" in text and "064_4000_0950.mp4" in text and "0953" in text
    rows = (tmp_path / "p.csv").read_text(encoding="utf-8").splitlines()
    assert rows[0] == "Omega,f_hexapod_Hz,T_s,Omega_set,video" and len(rows) == 5
    assert main(["plan", "0.95", "1", "--width", "500", "--depth", "400", "--freqs-only"]) == 0
    assert capsys.readouterr().out.split() == ["1.1793", "1.2414"]


def test_cli_plan_from_config_and_errors(capsys):
    example = Path(__file__).parent / "fixtures" / "config_example.toml"
    assert main(["plan", "0.95", "--config", str(example)]) == 0
    assert "example_0950.mp4" in capsys.readouterr().out
    assert main(["plan", "0.95", "--width", "500"]) == 1
    assert main(["plan", "0.95:-0.01:0.9", "--width", "500", "--depth", "400"]) == 1
    assert "Error" in capsys.readouterr().out
