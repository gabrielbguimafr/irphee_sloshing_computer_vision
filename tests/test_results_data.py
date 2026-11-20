"""Data side of the Results page: scanning, overlay curves, peaks."""

import numpy as np
import pytest

from slosh.gui.results_data import (
    VIEW_BY_KEY,
    available_items,
    build_curves,
    find_peaks_auto,
    load_file,
    scan_folder,
)
from slosh.matlab_compat import save_ascii


def _series(folder, name, n=600, fps=60.0, f=1.2, amp=20.0, phase=0.0):
    t = np.arange(1, n + 1) / fps
    y = amp * np.sin(2 * np.pi * f * t + phase)
    y[:60] = np.nan                                   # outside the steady window, as in the pipeline
    save_ascii(folder / name, np.column_stack([t, y]))
    return t, y


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "out"
    d.mkdir()
    save_ascii(d / "response_phase.dat", [[0.95, -40.0, 2.0], [0.90, -5.0, 1.0]])
    save_ascii(d / "dados_fase.dat", [[0.90, -999.0]])          # legacy name: the current one wins
    save_ascii(d / "response_surface.dat", [[0.9, 3.0, 2.0, 5.0, 0.1, 0.2]])
    _series(d, "cm_x_0960.dat")
    _series(d, "dados_movimento_cm_0970.dat", f=1.25)            # legacy series name
    save_ascii(d / "tank_0960.dat", np.arange(600.0))            # one column, no time
    save_ascii(d / "my_notes.dat", [[1, 2, 3], [2, 4, 6]])       # unknown name
    return d


def test_scan_recognises_current_legacy_and_other_files(folder):
    rs = scan_folder(folder)
    assert rs.response["phase"].name == "response_phase.dat"
    assert set(rs.response) == {"phase", "surface"}
    assert rs.freqs("cm_x") == ["0960", "0970"]
    assert rs.freqs("hysteresis") == ["0960"]
    assert list(rs.other) == ["my_notes.dat"]
    assert rs.label == "" + folder.parent.name + "/out"


def test_response_curves_sorted_by_omega_with_errors(folder):
    rs = scan_folder(folder)
    (c,) = build_curves(VIEW_BY_KEY["r_phase"], [rs])
    np.testing.assert_allclose(c.x, [0.90, 0.95])
    np.testing.assert_allclose(c.y, [-5.0, -40.0])
    np.testing.assert_allclose(c.err, [1.0, 2.0])
    crest, trough = build_curves(VIEW_BY_KEY["r_surface"], [rs])
    assert (crest.sub, trough.sub) == ("crests", "troughs")
    assert crest.err[0] == pytest.approx(0.1) and trough.err[0] == pytest.approx(0.2)


def test_overlay_of_two_sets_and_two_frequencies(folder, tmp_path):
    a = scan_folder(folder, "A")
    b = load_file(folder / "cm_x_0960.dat", "B")
    b.color = "#e5534b"
    view = VIEW_BY_KEY["s_cm_x"]
    assert available_items(view, [a, b]) == ["0960", "0970"]
    curves = build_curves(view, [a, b], ["0960", "0970"])
    assert [(c.set_index, c.item) for c in curves] == [(0, "0960"), (0, "0970"), (1, "0960")]
    assert curves[0].label == "A · Ω 0.960"
    assert curves[2].color == "#e5534b"                   # several sets: colour = set
    assert curves[0].linestyle != curves[1].linestyle     # … and line style = frequency
    b.visible = False
    assert len(build_curves(view, [a, b], ["0960"])) == 1


def test_tank_gets_the_time_of_the_other_series_and_hysteresis(folder):
    rs = scan_folder(folder)
    (tank,) = build_curves(VIEW_BY_KEY["s_tank"], [rs], ["0960"])
    assert tank.x[0] == pytest.approx(1 / 60) and tank.y[-1] == 599
    (loop,) = build_curves(VIEW_BY_KEY["s_hysteresis"], [rs], ["0960"])
    np.testing.assert_allclose(loop.x, np.arange(600.0))


def test_other_files_are_plotted_column_by_column(folder):
    rs = scan_folder(folder)
    curves = build_curves(VIEW_BY_KEY["other"], [rs], ["my_notes.dat"])
    assert [c.sub for c in curves] == ["col 2", "col 3"]
    np.testing.assert_allclose(curves[1].y, [3, 6])


def test_unreadable_file_is_reported_not_raised(tmp_path):
    p = tmp_path / "response_phase.dat"
    p.write_text("not numbers\n")
    errors = []
    assert build_curves(VIEW_BY_KEY["r_phase"], [load_file(p)], errors=errors) == []
    assert errors


def test_peaks_one_per_cycle_and_period(tmp_path):
    t, y = _series(tmp_path, "s.dat", n=1800, f=1.2, amp=10.0)
    y = y + 0.3 * np.sin(2 * np.pi * 9.0 * t)                # ripple must not add peaks
    pk = find_peaks_auto(t, y)
    n_cycles = (t[-1] - t[60]) * 1.2
    assert abs(pk.i_max.size - n_cycles) <= 1 and abs(pk.i_min.size - n_cycles) <= 1
    assert pk.period == pytest.approx(1 / 1.2, rel=2e-3)
    st = pk.stats(y)
    assert st["mean_max"] == pytest.approx(10.0, abs=0.5)
    assert st["semi_amplitude"] == pytest.approx(10.0, abs=0.5)
    assert np.all(np.isfinite(y[pk.i_max]))                   # never inside the NaN stretch
