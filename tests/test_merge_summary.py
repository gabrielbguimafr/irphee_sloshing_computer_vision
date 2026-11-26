"""Response files when only part of a series is (re)processed."""

import numpy as np

from slosh.config import Config, Roi
from slosh.filenames import response_name
from slosh.pipeline import VideoResult, merge_summary, save_summary


def _cfg(out):
    r = Roi(0, 10, 0, 10)
    return Config("t", "v_{freq}.mp4", out, out, out / "a.mat", out / "b.mat", r, r, [])


def _result(freq, phase):
    e = np.empty(0)
    return VideoResult(freq, 60.0, 10, 1, 10, e, e, e, e, e, e, e, e, np.empty((0, 0)), e,
                       phase_deg=phase, err_phase_deg=1.0, x_hat_pct=phase / 10)


def _rows(out, kind):
    return np.loadtxt(out / response_name(kind), ndmin=2)


def test_without_previous_files_it_equals_save_summary(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    res = [_result("0900", -5.0), _result("0950", -40.0)]
    save_summary(_cfg(a), res)
    merge_summary(_cfg(b), res[:1])
    merge_summary(_cfg(b), res[1:])          # incremental, as the interface does
    for p in sorted(a.iterdir()):
        assert p.read_bytes() == (b / p.name).read_bytes(), p.name


def test_reprocessing_one_frequency_keeps_the_others(tmp_path):
    cfg = _cfg(tmp_path)
    save_summary(cfg, [_result("0900", -5.0), _result("0950", -40.0), _result("1000", -170.0)])
    merge_summary(cfg, [_result("0950", -45.0), _result("1010", -175.0)])
    ph = _rows(tmp_path, "phase")
    np.testing.assert_allclose(ph[:, 0], [0.90, 0.95, 1.00, 1.01])     # replaced in place + appended
    np.testing.assert_allclose(ph[:, 1], [-5.0, -45.0, -170.0, -175.0])
    np.testing.assert_allclose(_rows(tmp_path, "cm_x")[:, 1], [-0.5, -4.5, -17.0, -17.5])


def test_file_with_other_columns_is_rewritten(tmp_path):
    cfg = _cfg(tmp_path)
    np.savetxt(tmp_path / response_name("phase"), [[0.9, -5.0]])      # old file, no error column
    notes = []
    merge_summary(cfg, [_result("0950", -40.0)], log=notes.append)
    ph = _rows(tmp_path, "phase")
    assert ph.shape == (1, 3) and ph[0, 1] == -40.0
    assert any("columns" in n for n in notes)


def test_a_new_frequency_lands_in_omega_order(tmp_path):
    cfg = _cfg(tmp_path)
    save_summary(cfg, [_result("0900", -5.0), _result("1000", -170.0)])
    merge_summary(cfg, [_result("0950", -45.0)], log=lambda *_: None)
    np.testing.assert_allclose(_rows(tmp_path, "phase")[:, 0], [0.90, 0.95, 1.00])
    np.testing.assert_allclose(_rows(tmp_path, "phase")[:, 1], [-5.0, -45.0, -170.0])


def test_clear_summary_removes_only_the_response_files(tmp_path):
    from slosh.pipeline import clear_summary
    cfg = _cfg(tmp_path)
    save_summary(cfg, [_result("0900", -5.0)])
    (tmp_path / "cm_x_0900.dat").write_text("1 2\n")
    removed = clear_summary(cfg, log=lambda *_: None)
    assert len(removed) == 8 and not (tmp_path / response_name("phase")).exists()
    assert (tmp_path / "cm_x_0900.dat").exists()
