"""What an error means and what fixes it (slosh.errors), and the processing history (slosh.runlog)."""

import json
from pathlib import Path

import numpy as np
import pytest

from slosh import runlog
from slosh.config import load_config
from slosh.errors import advise
from slosh.pipeline import VideoResult, save_video_result

EXAMPLE = Path(__file__).parents[1] / "tests" / "fixtures" / "config_example.toml"


@pytest.mark.parametrize("error, exists, title, first", [
    ("FileNotFoundError: Could not open the video: D:/v/a_1110.mp4", False, "The video file is missing", "reveal"),
    ("FileNotFoundError: Could not open the video: D:/v/a_1110.mp4 (moov atom not found)", True,
     "The video could not be read", "reveal"),
    ("ValueError: frame 9000 does not exist (the video has 5000)", True,
     "The time window goes past the end of the video", "runs"),
    ("BrokenProcessPool: a process ended abruptly", None, "Not enough memory", "one_at_a_time"),
    ("Calibration could not be used: No calibration found: x.json does not exist", None,
     "The calibration cannot be used", "calibration"),
    ("PermissionError: [Errno 13] Permission denied: 'cm_x_0960.dat'", None, "The results cannot be written",
     "results_folder"),
    ("ValueError: Calibration INCOMPATIBLE with the dot ROI", None, "The calibration cannot be used", "calibration"),
    ("KeyError: 3", None, "Unexpected error", "retry"),
])
def test_advice_for_the_errors_of_the_processing(error, exists, title, first):
    a = advise(error, exists)
    assert a.title == title and a.actions[0] == first and a.actions[-2:] == ["log", "copy"]
    if "could not be read" in title:
        assert "decoder" in a.actions


def _cfg(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    cfg = load_config(p)
    cfg.set_output_folder(tmp_path / "out")
    return cfg


def _result(freq, n=600):
    t = np.arange(1, n + 1) / 60.0
    z = np.zeros(n)
    return VideoResult(freq, 60.0, n, 61, 540, t, z, z, z, z, z, z, z, np.zeros((3, 0)), np.zeros(3),
                       x_hat_pct=4.84, err_x_hat_pct=0.09, phase_deg=-61.0, timings={"total_s": 212.0},
                       quality={"frames": 480, "dot_rebuilt": 60, "position_held": 0, "surface_lost": 0,
                                "surface_held": 0})


def test_each_video_saved_or_failed_goes_into_the_history(tmp_path):
    cfg = _cfg(tmp_path)
    assert cfg.source == (tmp_path / "c.toml").resolve()
    save_video_result(cfg, _result("0960"))
    runlog.record_failed(cfg, "0970", FileNotFoundError("Could not open the video: x.mp4"))
    (tmp_path / "c.toml").write_text((tmp_path / "c.toml").read_text(encoding="utf-8").replace(
        "V_drop", "S_drop"), encoding="utf-8")                          # the file changes afterwards
    save_video_result(cfg, _result("0980"))
    h = runlog.read(cfg.output_data)
    assert [(e["freq"], e["state"]) for e in h] == [("0960", "done"), ("0970", "failed"), ("0980", "done")]
    e = h[0]
    assert e["results"]["x_hat_pct"] == 4.84 and e["frames"] == [61, 540] and e["time_s"] == 212.0
    assert e["warnings"] and e["warnings"][0].startswith("a dot rebuilt")
    assert e["user"] and e["slosh"] and e["python"] and e["config_name"] == "example"
    assert e["settings"]["surface filter"] == "V_drop" and e["how"] in ("interface", "command line")
    assert h[1]["error"] == "FileNotFoundError: Could not open the video: x.mp4" and "results" not in h[1]
    c0 = runlog.copy_path(cfg.output_data, h[0]["config_copy"])
    c2 = runlog.copy_path(cfg.output_data, h[2]["config_copy"])
    assert c0 != c2 and "V_drop" in c0.read_text(encoding="utf-8") and "S_drop" in c2.read_text(encoding="utf-8")
    assert "0960  done  X̂ = 4.84 %  config example" in runlog.describe(e)
    with (cfg.output_data / runlog.FILE).open("a", encoding="utf-8") as fh:
        fh.write("not json\n")
    assert len(runlog.read(cfg.output_data)) == 3                      # a broken line is left out


def test_a_lock_left_behind_does_not_block_the_history(tmp_path, monkeypatch):
    monkeypatch.setattr(runlog, "LOCK_TIMEOUT_S", 0.1)
    (tmp_path / (runlog.FILE + ".lock")).write_text("")
    runlog.append(tmp_path, {"a": 1})
    assert [json.loads(x) for x in (tmp_path / runlog.FILE).read_text().splitlines()] == [{"a": 1}]
    assert not (tmp_path / (runlog.FILE + ".lock")).exists()


def test_the_history_on_the_command_line(tmp_path, capsys):
    from slosh.cli import main
    cfg = _cfg(tmp_path)
    save_video_result(cfg, _result("0960"))
    assert main(["history", str(tmp_path / "c.toml"), "--output", str(tmp_path / "out")]) == 0
    out = capsys.readouterr().out
    assert "0960  done" in out and "1 entry" in out
