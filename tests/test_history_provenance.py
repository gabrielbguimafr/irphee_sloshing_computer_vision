"""Undo / redo history (gui.history), the settings each video was processed with (slosh.provenance)
and a new series from one already set up (gui.new_series): the parts without Qt."""

from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")

from slosh.config import load_config  # noqa: E402
from slosh.gui.history import History, changed_keys, describe  # noqa: E402
from slosh.gui.new_series import report_text, series_values  # noqa: E402
from slosh.pipeline import VideoResult, save_video_result  # noqa: E402
from slosh.provenance import changes, outdated, settings, stored  # noqa: E402

EXAMPLE = Path(__file__).parents[1] / "tests" / "fixtures" / "config_example.toml"


# ------------------------------------------------------------------ history
def test_history_undo_redo_and_a_new_branch():
    h = History(limit=4)
    h.reset({"a": 1})
    assert not h.can_undo() and not h.push({"a": 1})                  # the same state is not stored twice
    for v in (2, 3):
        h.push({"a": v})
    assert h.undo() == {"a": 2} and h.undo() == {"a": 1} and h.undo() is None
    assert h.redo() == {"a": 2}
    h.push({"a": 9})                                                  # a change after an undo: no redo of 3
    assert not h.can_redo() and h.undo() == {"a": 2}
    for v in range(10, 20):
        h.push({"a": v})
    n = 0
    while h.undo() is not None:
        n += 1
    assert n == 3                                                     # only the last 4 states are kept


def test_changed_keys_name_what_differs():
    a = {"": {"name": "x"}, "roi": {"y_min": 1, "y_max": 2}, "runs_raw": [["0900", "1"]]}
    b = {"": {"name": "x"}, "roi": {"y_min": 5, "y_max": 2}, "runs_raw": [["0900", "2"]]}
    assert changed_keys(a, b) == ["roi.y_min", "runs_raw"]
    assert describe(["a", "b", "c", "d", "e", "f"], 3) == "a, b, c and 3 more"


# ------------------------------------------------------------------ provenance
def _cfg(tmp_path, text_change=None):
    text = EXAMPLE.read_text(encoding="utf-8")
    if text_change:
        text = text_change(text)
    p = tmp_path / "c.toml"
    p.write_text(text, encoding="utf-8")
    cfg = load_config(p)
    cfg.set_output_folder(tmp_path / "out")
    return cfg


def _result(freq, fps=60.0, n=6000, fs=600, fe=2400):
    t = np.arange(1, n + 1) / fps
    z = np.zeros(n)
    return VideoResult(freq, fps, n, fs, fe, t, z, z, z, z, z, z, z, np.zeros((3, 0)), np.zeros(3))


def test_the_settings_go_with_the_results_and_say_what_changed(tmp_path):
    cfg = _cfg(tmp_path)
    run = next(r for r in cfg.runs if r.freq == "0960")
    fs, fe = round(run.t_start * 60), round(run.t_end * 60)
    save_video_result(cfg, _result("0960", fs=fs, fe=fe))
    save_video_result(cfg, _result("0970", fs=fs, fe=fs + 299))       # a quick test: 300 frames
    rec = stored(cfg.output_data, "0960")
    assert rec["surface filter"] == "V_drop" and rec["time window"] == [run.t_start, run.t_end]
    assert rec["limited"] is False and rec["calibration"] is None          # no calibration file here
    assert stored(cfg.output_data, "0980") is None                    # not processed
    assert outdated(cfg, ["0960", "0970", "0980"]) == {"0970": ["only 300 frames (a quick test)"]}

    cfg.filter_mode = "S_drop"
    cfg.roi = type(cfg.roi)(cfg.roi.y0 + 10, cfg.roi.y1, cfg.roi.x0, cfg.roi.x1)
    out = outdated(cfg, ["0960", "0970"])
    assert out["0960"] == ["surface ROI", "surface filter"]
    assert "only 300 frames (a quick test)" in out["0970"]
    assert changes({**settings(cfg, "0960"), "limited": False}, settings(cfg, "0960")) == []


def test_old_results_without_a_record_are_not_judged(tmp_path):
    cfg = _cfg(tmp_path)
    cfg.output_data.mkdir(parents=True)
    np.savez_compressed(cfg.output_data / "result_0960.npz", time=np.zeros(3))
    assert outdated(cfg, ["0960"]) == {}



def test_the_amplitude_method_makes_results_out_of_date_only_when_changed(tmp_path):
    """Results saved before the setting existed were made with "peaks": not out of date because
    of it. Another method is recorded and judged both ways."""
    cfg = _cfg(tmp_path)
    run = next(r for r in cfg.runs if r.freq == "0960")
    fs, fe = round(run.t_start * 60), round(run.t_end * 60)
    save_video_result(cfg, _result("0960", fs=fs, fe=fe))
    assert "amplitude method" not in stored(cfg.output_data, "0960")       # the default is not written
    assert outdated(cfg, ["0960"]) == {}
    cfg.amplitude_method = "rms"
    assert outdated(cfg, ["0960"]) == {"0960": ["amplitude method"]}
    save_video_result(cfg, _result("0960", fs=fs, fe=fe))
    assert stored(cfg.output_data, "0960")["amplitude method"] == "rms"
    assert outdated(cfg, ["0960"]) == {}
    cfg.amplitude_method = "peaks"                                          # back to the default
    assert outdated(cfg, ["0960"]) == {"0960": ["amplitude method"]}


# ------------------------------------------------------------------ a new series from one set up
def test_series_values_copy_what_does_not_change():
    from slosh.gui.config_doc import ConfigDoc
    base = ConfigDoc.load(EXAMPLE).values()
    new = ConfigDoc.new("064_1465").values()
    new["paths"]["video"] = "D:/1465/064_1465_{freq}.mp4"
    new["paths"]["output_data"] = "results/064_1465/data"
    new["paths"]["output_figures"] = "results/064_1465/figures"
    codes = ["0900", "0960", "1110", "1000d"]                         # 1110: not in 064_4000; 1000d: decay
    v, rep = series_values(base, new, 146.5, codes)
    assert v[""]["name"] == "064_1465" and "Set up from example" in v[""]["description"]
    assert v["paths"]["video"] == "D:/1465/064_1465_{freq}.mp4" and v["paths"]["calibration"] is None
    assert v["tank"]["water_depth_mm"] == 146.5 and v["tank"]["width_mm"] == base["tank"]["width_mm"]
    assert v["roi"] == base["roi"] and v["detection"]["filter_mode"] == base["detection"]["filter_mode"]
    i = base["runs"]["freq"].index("0960")
    assert v["runs"]["freq"] == ["0900", "0960"] and v["runs"]["t_start"][1] == base["runs"]["t_start"][i]
    assert rep["new"] == ["1110"] and "0905" in rep["dropped"] and rep["depth_changed"]
    text = report_text(rep, 146.5)
    assert "1110" in text and "water depth 146.5 mm" in text and "calibrate" in text
