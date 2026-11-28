"""`slosh filters`: ranking of the (decoder, filter) pairs on a synthetic video."""

import csv

import cv2
import numpy as np
import pytest

from test_calibrate import CONFIG, H, W, WALLS, scene  # noqa: E402

from slosh import filter_rank as R
from slosh.cli import main
from slosh.config import load_config


def frame(k: int, rng) -> np.ndarray:
    """The synthetic scene with a moving, tilted surface and pixel noise (RGB)."""
    f = scene()
    air = np.array((220, 200, 150), np.uint8)
    water = np.array((120, 140, 100), np.uint8)
    x = np.arange(W)
    row = (120 + 15 * np.sin(k / 5) * (x - W / 2) / (W / 2)).astype(int)
    for j in range(WALLS[0], WALLS[1] + 1):
        f[:row[j], j] = air
        f[row[j]:, j] = water
    noise = rng.normal(0, 4, f.shape)
    return np.clip(f + noise, 0, 255).astype(np.uint8)


@pytest.fixture(scope="module")
def experiment(tmp_path_factory):
    root = tmp_path_factory.mktemp("rank")
    (root / "videos").mkdir()
    rng = np.random.default_rng(1)
    w = cv2.VideoWriter(str(root / "videos" / "exp_0900.avi"), cv2.VideoWriter_fourcc(*"MJPG"), 30.0, (W, H))
    for k in range(40):
        w.write(frame(k, rng)[..., ::-1].copy())
    w.release()
    (root / "c.toml").write_text(CONFIG.replace("t_end = [0.5]", "t_end = [1.2]")
                                 + '\n[reading]\ndecoder = "opencv"\n', encoding="utf-8")
    return root


def test_the_surface_filters_rank_above_the_wrong_ones(experiment):
    cfg = load_config(experiment / "c.toml")
    filters = ["V_drop", "L_drop", "V_rise", "S_drop"]
    scores = R.rank_video(cfg, None, cfg.runs[0], ["opencv"], filters, n_pairs=4, log=lambda *_: None)
    by = {s.filter: s for s in scores}
    assert set(by) == set(filters)
    good, bad = min(by["V_drop"].score, by["L_drop"].score), max(by["V_rise"].score, by["S_drop"].score)
    assert good > 0.4 and good > bad + 0.2, {f: round(s.score, 2) for f, s in by.items()}
    assert by["V_drop"].coverage > 0.95 and by["V_drop"].agreement_px < 2
    comp = by["V_drop"].components()
    assert set(comp) == {"coverage", "smoothness", "contrast", "stability", "agreement"}
    assert abs(np.prod(list(comp.values())) - by["V_drop"].score) < 1e-9


def test_one_vote_per_filter_and_offset_tolerance():
    """Four decoders of one filter do not outvote another filter; a constant offset of
    a few px (the side of the same edge) is not a disagreement, another edge is."""
    cols = 50
    base = np.full(cols, 100.0)

    def s(flt, dec, prof):
        p = R.PairScore("0900", dec, flt, coverage=1.0, smoothness=1.0, snr=50.0)
        p.profiles = [(prof, prof)]
        return p
    scores = ([s("B_drop", d, base + 3) for d in ("opencv", "auto", "bt709", "bt601")]
              + [s("V_drop", "auto", base), s("L_drop", "auto", base), s("Lab_b_rise", "auto", base + 40)])
    R._agreement(scores)
    by = {(x.filter, x.decoder): x for x in scores}
    assert by[("V_drop", "auto")].agreement_px == 0                       # 3 px off the consensus: tolerated
    assert by[("B_drop", "auto")].agreement_px == 0
    assert by[("Lab_b_rise", "auto")].agreement_px > 30                   # another edge
    assert by[("V_drop", "auto")].score > by[("Lab_b_rise", "auto")].score


def test_columns_and_samples():
    class Run:
        t_start, t_end = 1.0, 2.0
    ks = R.sample_frames(Run, 30.0, 100, 5)
    assert ks[0] == 30 and ks[-1] <= 59 and len(ks) == 5
    assert R.columns(None, None, 1000, 0) == (100, 899)                # no calibration: central 80 %


def test_command_line_writes_the_csv(experiment, capsys):
    out = experiment / "scores.csv"
    assert main(["filters", str(experiment / "c.toml"), "--filters", "V_drop", "V_rise",
                 "--decoders", "opencv", "--pairs", "3", "--csv", str(out)]) == 0
    text = capsys.readouterr().out
    assert "Best: decoder = \"opencv\", filter_mode = \"V_drop\"" in text and "← configuration" in text
    rows = list(csv.DictReader(open(out, encoding="utf-8")))
    assert {r["filter"] for r in rows} == {"V_drop", "V_rise"} and "c_agreement" in rows[0]
