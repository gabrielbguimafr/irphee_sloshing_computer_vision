"""Figures: generation of the 10 V12 .png files with synthetic data (no video, no window)."""

import numpy as np

from slosh import plots

VIDEO_FIGS = [
    "amp_left_right_0960.png",
    "crests_troughs_0960.png",
    "cm_x_0960.png",
    "cm_y_0960.png",
    "tank_0960.png",
    "hysteresis_0960.png",
]
RESPONSE_FIGS = [
    "response_surface.png",
    "response_phase.png",
    "response_cm_x.png",
    "response_cm_y.png",
]


def _series(n=600, fps=30.0):
    t = np.arange(1, n + 1) / fps
    s = np.sin(2 * np.pi * 1.2 * t)
    nan = np.full(n, np.nan)
    window = slice(100, 500)  # outside the window the series are NaN, as in V12

    def win(v):
        out = nan.copy()
        out[window] = v[window]
        return out

    return t, win(20 * s), win(2 * s**2), win(3 * np.cos(2 * np.pi * 1.2 * t)), win(30 * s), win(-25 * s), win(
        20 + 10 * s), win(-10 - 5 * s)


def test_figure_name():
    assert plots.figure_name("cm_x", "", "0960") == "cm_x_0960.png"
    assert plots.figure_name("cm_x", "064", "0960") == "cm_x_064_0960.png"


def test_video_figures_writes_the_6_png(tmp_path):
    t, cmx, cmy, tk, al, ar, cr, tr = _series()
    plots.video_figures(tmp_path, "0960", t, cmx, cmy, tk, al, ar, cr, tr)
    for name in VIDEO_FIGS:
        assert (tmp_path / name).stat().st_size > 0, name


def test_response_figures_with_and_without_errors(tmp_path):
    om = np.array([0.98, 0.90, 0.95, 1.00])  # deliberately unsorted
    v = np.array([3.0, 1.0, 2.0, 2.5])
    err = np.array([0.1, np.nan, 0.2, 0.1])  # NaN = point without a bar
    plots.response_figures(tmp_path / "with", 1.24, om, v, v / 2, -90 * v / 3, v, v / 5,
                           err, err, err, err, err)
    plots.response_figures(tmp_path / "without", 1.24, om, v, v / 2, -90 * v / 3, v, None)
    for name in RESPONSE_FIGS:
        assert (tmp_path / "with" / name).exists()
    # without Ŷ the F10-Y figure is not made
    assert not (tmp_path / "without" / "response_cm_y.png").exists()
    assert (tmp_path / "without" / "response_cm_x.png").exists()


def _save(path, A):
    np.savetxt(path, np.atleast_2d(A))


def test_redraw_from_legacy_matlab_files(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    om = np.array([0.90, 0.95, 1.00])
    # legacy MATLAB names and old format (2 / 4 columns, no errors)
    _save(data / "dados_fase.dat", np.column_stack([om, [-5, -90, -170]]))
    _save(data / "dados_cm_total_percent.dat", np.column_stack([om, [1, 5, 2]]))
    _save(data / "dados_superficie_percent.dat", np.column_stack([om, [3, 20, 8], [2, 10, 5], [5, 30, 13]]))
    t, cmx, cmy, tk, al, ar, cr, tr = _series()
    _save(data / "dados_movimento_cm_0960.dat", np.column_stack([t, cmx]))
    _save(data / "dados_movimento_tanque_0960.dat", tk[:, None])
    _save(data / "dados_cristas_vales_0960.dat", np.column_stack([t, cr, tr]))
    # no amp_lr and no cm_y: those figures come out empty, without errors

    figs = tmp_path / "figs"
    assert plots.video_figures_from_files(data, figs, "0960")
    assert not plots.video_figures_from_files(data, figs, "0970")
    assert plots.response_figures_from_files(data, figs, 1.24)
    for name in VIDEO_FIGS + RESPONSE_FIGS[:3]:
        assert (figs / name).exists(), name


def test_redraw_from_current_files_with_errors(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    om = np.array([0.90, 0.95, 1.00])
    _save(data / "response_phase.dat", np.column_stack([om, [-5, -90, -170], [0.1, 2, 0.5]]))
    _save(data / "response_cm_x.dat", np.column_stack([om, [1, 5, 2], [0.1, 0.2, 0.1]]))
    t, cmx, *_ = _series()
    _save(data / "cm_x_0960.dat", np.column_stack([t, cmx]))
    figs = tmp_path / "figs"
    assert plots.response_figures_from_files(data, figs, 1.24)
    assert plots.video_figures_from_files(data, figs, "0960", prefix="064")
    assert (figs / "cm_x_064_0960.png").exists()


def test_redraw_with_a_single_frequency(tmp_path):
    """Regression: a one-row response file (one video processed) was read as a column."""
    data = tmp_path / "data"
    data.mkdir()
    _save(data / "response_phase.dat", [0.90, -4.1, 0.1])
    _save(data / "response_cm_x.dat", [0.90, 0.87, 0.02])
    _save(data / "response_surface.dat", [0.90, 4.9, 3.7, 0.0, 0.05, 0.05])
    figs = tmp_path / "figs"
    assert plots.response_figures_from_files(data, figs, 1.24)
    assert (figs / "response_cm_x.png").exists()
