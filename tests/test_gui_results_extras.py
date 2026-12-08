"""Results page, items 48–51: a point of a response curve opens its frequency, the space-time
plot of η, the difference to a reference set and the figure for an article."""

import os

import numpy as np
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from slosh.gui.results_compare import differences  # noqa: E402
from slosh.gui.results_data import Curve  # noqa: E402
from slosh.gui.results_eta import color_limit, has_eta, load_eta  # noqa: E402
from slosh.matlab_compat import save_ascii  # noqa: E402

FPS, N_X, FS, N_WIN, N_ALL = 60.0, 41, 61, 120, 240   # window: frames 61–180 of a 240-frame video
H = 300.0


@pytest.fixture(scope="module")
def app():
    QSettings.setDefaultFormat(QSettings.IniFormat)
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def page(app, tmp_path, monkeypatch):
    ini = str(tmp_path / "s.ini")
    monkeypatch.setattr("slosh.gui.figure_export._settings", lambda: QSettings(ini, QSettings.IniFormat))
    from slosh.gui.results import ResultsPage
    p = ResultsPage()
    p.resize(1100, 700)
    p.show()
    app.processEvents()
    yield p
    p.close()


def _eta(n_win=N_WIN):
    """Mode 1 standing wave: ζ = A cos(πξ/W) sin(ωt), plus a hole (not detected)."""
    xi = np.linspace(0, 500, N_X)
    t = (FS + np.arange(n_win)) / FPS
    z = 20 * np.cos(np.pi * xi / 500)[:, None] * np.sin(2 * np.pi * 1.1 * t)[None, :]
    z[3, 10] = np.nan
    return xi, H + z


def _folder(root, freqs=("0960", "0970"), xhat=(4.0, 3.0), err=(0.1, 0.1), npz=True, dat=False):
    root.mkdir(parents=True, exist_ok=True)
    om = [int(f) / 1000 for f in freqs]
    save_ascii(root / "response_cm_x.dat", np.column_stack([om, xhat, err]))
    for f in freqs:
        t = np.arange(1, N_ALL + 1) / FPS
        cm = np.full(N_ALL, np.nan)
        cm[FS - 1: FS - 1 + N_WIN] = np.sin(t[FS - 1: FS - 1 + N_WIN])
        save_ascii(root / f"cm_x_{f}.dat", np.column_stack([t, cm]))
        save_ascii(root / f"tank_{f}.dat", np.sin(t))
        xi, eta = _eta()
        if npz:
            np.savez_compressed(root / f"result_{f}.npz", eta=eta.astype(np.float32), xi_mm=xi, time=t,
                                frame_start=FS, frame_end=FS + N_WIN - 1)
        if dat:
            save_ascii(root / f"eta_profile_{f}.dat", eta)
    return root


# ------------------------------------------------------------------ η(x, t)
def test_eta_from_the_npz_has_its_axes(tmp_path):
    d = _folder(tmp_path / "a")
    assert has_eta(d, "0960") and not has_eta(d, "0990")
    f = load_eta(d, "0960")
    assert f.xi_mm and f.t_s and f.source.suffix == ".npz"
    assert f.zeta.shape == (N_WIN, N_X)
    np.testing.assert_allclose(f.t[[0, -1]], [FS / FPS, (FS + N_WIN - 1) / FPS])
    assert f.h_mm == pytest.approx(H, abs=0.5)
    i, j, z = f.value_at(0.0, f.t[30])                    # left wall, 30th frame
    assert (i, j) == (30, 0) and z == pytest.approx(20 * np.sin(2 * np.pi * 1.1 * f.t[30]) + H - f.h_mm, abs=1e-3)
    assert f.value_at(600.0, f.t[0]) is None
    assert color_limit(f.zeta) == pytest.approx(20, rel=0.05)


def test_eta_from_the_dat_takes_the_time_of_the_cm_window(tmp_path):
    d = _folder(tmp_path / "m", npz=False, dat=True)
    f = load_eta(d, "0960")
    assert not f.xi_mm and f.t_s and f.source.name == "eta_profile_0960.dat"
    assert f.xi[0] == 0 and f.xi[-1] == 1
    np.testing.assert_allclose(f.t[0], FS / FPS)


# ------------------------------------------------------------------ difference
def _c(x, y, si, err=None, item="", sub="", table=False):
    c = Curve(np.asarray(x, float), np.asarray(y, float), None if err is None else np.asarray(err, float), f"s{si}",
              si, item, sub, None)
    c.table = table
    return c


def test_differences_interpolate_the_reference_inside_its_range():
    ref = _c([0.90, 0.95, 1.00], [1.0, 2.0, 3.0], 0, err=[0.3, 0.3, 0.3])
    other = _c([0.90, 0.925, 1.00, 1.05], [1.5, 1.5, 3.0, 9.0], 1, err=[0.4, 0.4, 0.4, 0.4])
    (d,) = differences([ref, other], 0)
    np.testing.assert_allclose(d.d[:3], [0.5, 0.0, 0.0], atol=1e-12)
    assert np.isnan(d.d[3])                                # outside the reference: not extrapolated
    np.testing.assert_allclose(d.err[:3], 0.5)            # √(0.3² + 0.4²)
    assert d.n == 3 and d.max_abs == pytest.approx(0.5) and d.mean == pytest.approx(0.5 / 3)
    assert "3 points" in d.describe(" %")


def test_differences_match_frequency_and_sub_curve_and_tables():
    refs = [_c([0, 1], [0, 1], 0, item="0960", sub="crests"), _c([0, 1], [0, -1], 0, item="0960", sub="troughs")]
    other = [_c([0, 1], [0, 2], 1, item="0960", sub="troughs")]
    (d,) = differences(refs + other, 0)
    assert d.ref is refs[1] and d.d[1] == pytest.approx(3)
    paper = _c([0.95], [2.5], 2, sub="X̂ paper", table=True)          # a table: its own column name
    (dp,) = differences([_c([0.9, 1.0], [2.0, 3.0], 0), paper], 0)
    assert dp.d[0] == pytest.approx(0.0)
    (dr,) = differences([_c([0.9, 1.0], [2.0, 3.0], 0), paper], 2)  # the paper as the reference
    assert dr.n == 0


# ------------------------------------------------------------------ figure for an article
def test_latex_text_keeps_cmr10_to_ascii():
    from slosh.gui.figure_export import ExportStyle, PRESETS, figure_rc, latex_text
    assert latex_text("Ω = f / f₁") == r"$\Omega$ = f / $f_{1}$"
    assert latex_text("Phase lag Δφ (deg)") == r"Phase lag $\Delta\varphi$ (deg)"
    assert latex_text("X̂ (% of tank width)") == r"$\hat{X}$ ($\%$ of tank width)"
    assert latex_text("a — b · c") == r"a - b $\cdot$ c"
    assert latex_text("$x$") == "$x$"
    from slosh.gui.results_data import VIEWS
    for v in VIEWS:                                       # nothing left outside ASCII / mathtext
        for t in (v.title, v.xlabel, v.ylabel):
            out = latex_text(t)
            assert all(ord(ch) < 127 for ch in out), (t, out)
    st = PRESETS["Article — one column (8.6 cm)"]
    assert st.fmt == "pdf" and not st.title and figure_rc(st)["mathtext.fontset"] == "cm"
    assert st.size_scale < 1 < PRESETS["Slides — 16:9"].size_scale and ExportStyle().size_scale == 1


def test_the_dialog_presets_become_custom_when_edited(app, tmp_path, monkeypatch):
    ini = str(tmp_path / "s.ini")
    monkeypatch.setattr("slosh.gui.figure_export._settings", lambda: QSettings(ini, QSettings.IniFormat))
    from slosh.gui.figure_export import PRESETS, ExportDialog, load_style
    d = ExportDialog()
    d.preset.setCurrentText("Article — two columns (17.8 cm)")
    assert d.style() == PRESETS["Article — two columns (17.8 cm)"] and not d.dpi.isEnabled()   # PDF
    d.font_pt.setValue(7.0)
    assert d.preset.currentText() == "Custom"
    d.remember()
    name, st = load_style()
    assert name == "Custom" and st.font_pt == 7.0 and st.width_cm == 17.8 and st.font == "latex"
    again = ExportDialog()
    assert again.preset.currentText() == "Custom" and again.font_pt.value() == 7.0


# ------------------------------------------------------------------ the page
def _press(app, page, x, y, kind="button_press_event"):
    from matplotlib.backend_bases import MouseEvent
    ax = page.figure.axes[0]
    px, py = ax.transData.transform((x, y))
    MouseEvent(kind, page.canvas, px + 1, py + 1, button=1)._process()
    app.processEvents()


def test_a_point_of_the_response_curve_opens_its_frequency(app, page, tmp_path, monkeypatch):
    d = _folder(tmp_path / "A")
    video = tmp_path / "exp_0970.mp4"
    video.write_bytes(b"0")
    page.add_folder(d)
    page.select_view("r_cm_x")
    page.replay_lookup = lambda folder, f: 3 if f == "0970" else None
    page.video_lookup = lambda folder, f: video if f == "0970" else None
    menus, opened, replays = [], [], []
    monkeypatch.setattr(page, "_exec_menu", lambda m, pos: menus.append(m))
    monkeypatch.setattr(page, "_open_url", lambda url: opened.append(url.toLocalFile()))
    page.replay_requested.connect(lambda folder, f: replays.append((folder, f)))

    _press(app, page, 0.970, 3.0)
    m = menus[-1]
    acts = {a.text(): a for a in m.actions() if a.text()}
    assert "Ω 0.970" in m.actions()[0].text()
    assert acts["CM X time series"].isEnabled() and not acts["CM Y time series"].isEnabled()
    assert acts["Free surface η(x, t)"].isEnabled() and acts["Hysteresis loop (CM × tank)"].isEnabled()
    acts["Open the video"].trigger()
    acts["Replay in Processing (this session)"].trigger()
    assert [os.path.normcase(os.path.abspath(o)) for o in opened] == [os.path.normcase(str(video))]
    assert replays == [(d, "0970")]

    acts["Free surface η(x, t)"].trigger()
    assert page.current_view().key == "s_eta" and page.selected_items() == ["0970"]
    assert page.back_button.isVisibleTo(page) and "Horizontal CM amplitude" in page.back_button.text()
    assert len(page.figure.axes) == 2                                  # the map and its colour bar
    assert "mean level h = 300.00 mm" in page.stats_label.text()
    f = load_eta(d, "0970")
    from matplotlib.backend_bases import MouseEvent
    px, py = page.figure.axes[0].transData.transform((f.xi[0] + 1, f.t[30]))
    MouseEvent("motion_notify_event", page.canvas, px, py)._process()
    assert "ξ = 0.0 mm" in page.readout.text() and f"t = {f.t[30]:.3f} s" in page.readout.text()

    page.go_back()
    assert page.current_view().key == "r_cm_x" and not page.back_button.isVisibleTo(page)

    _press(app, page, 0.960, 4.0)                                    # no replay, no video for 0960
    acts = {a.text(): a for a in menus[-1].actions() if a.text()}
    assert not acts["Open the video"].isEnabled() and not acts["Replay in Processing (this session)"].isEnabled()
    acts["CM X time series"].trigger()
    assert page.current_view().key == "s_cm_x" and page.selected_items() == ["0960"]


def test_difference_to_a_reference_and_figure_for_an_article(app, page, tmp_path):
    from PIL import Image

    from slosh.gui.figure_export import PRESETS, ExportStyle
    a = _folder(tmp_path / "A", xhat=(4.0, 3.0))
    b = _folder(tmp_path / "B", xhat=(4.2, 2.9))
    page.add_folder(a, "A")
    page.add_folder(b, "B")
    page.select_view("r_cm_x")
    assert page.diff_box.isVisibleTo(page) and page.ref_box.count() == 2
    page.diff_box.setChecked(True)
    assert len(page.figure.axes) == 2 and len(page.diffs) == 1
    np.testing.assert_allclose(page.diffs[0].d, [0.2, -0.1], atol=1e-12)
    assert "B − reference:  2 points" in page.stats_label.text()
    page.ref_box.setCurrentIndex(1)                                    # B as the reference
    np.testing.assert_allclose(page.diffs[0].d, [-0.2, 0.1], atol=1e-12)

    st = ExportStyle(**{**PRESETS["Article — one column (8.6 cm)"].__dict__, "fmt": "png", "dpi": 300})
    out = page.save_figure(tmp_path / "fig", st)
    assert out.suffix == ".png"
    w, h = Image.open(out).size
    assert abs(w - 8.6 / 2.54 * 300) <= 1 and abs(h - 6.4 / 2.54 * 300) <= 1
    assert len(page.diffs) == 1 and len(page.figure.axes) == 2                        # the page is untouched
    pdf = page.save_figure(tmp_path / "fig.pdf", PRESETS["Article — one column (8.6 cm)"])
    assert pdf.read_bytes()[:4] == b"%PDF"

    page.select_view("s_eta")                                          # no difference for η
    assert not page.diff_box.isVisibleTo(page)


# ------------------------------------------------------------------ η(x) at one instant
def test_a_staircase_profile_becomes_a_continuous_curve():
    """Heights in whole pixels (steps): the curve goes through the centre of each step, stays
    within one step of the samples, and only covers the detected part (nothing at the walls)."""
    from slosh.gui.results_eta import continuous_profile
    x = np.linspace(0, 1, 401)
    true = 10 * np.sin(2 * np.pi * x)
    px = 0.43                                                   # mm per pixel
    row = np.round(true / px) * px                              # the detection: whole pixels
    row[:6] = np.nan                                            # meniscus at the left wall
    row[-4:] = np.nan
    row[200:205] = np.nan                                       # a gap inside
    p = continuous_profile(x, row)
    assert p.x[0] == pytest.approx(x[6]) and p.x[-1] == pytest.approx(x[-5])   # not extrapolated
    assert np.all(np.isfinite(p.zeta)) and np.all(np.diff(p.x) > 0)
    assert np.max(np.abs(np.interp(p.x_points, p.x, p.zeta) - p.zeta_points)) <= px + 1e-9
    fine = np.interp(p.x, x, true)
    assert np.max(np.abs(p.zeta - fine)) < px                   # closer to the true surface than a step
    assert np.mean(np.abs(np.diff(p.zeta)) == 0) < 0.05         # no staircase left
    assert p.gaps == 1 and not p.measured.all()
    inside = (p.x > x[199]) & (p.x < x[205])
    assert not p.measured[inside].any() and p.measured[~inside].all()
    assert continuous_profile(x, np.full(x.size, np.nan)).x.size == 0


def test_the_profile_view_goes_from_0_to_L_and_follows_the_instant(page, tmp_path):
    d = _folder(tmp_path / "a")
    page.add_folder(d)
    page._selected["series"] = ["0960"]
    page.select_view("s_eta_profile")
    page._refresh_items()
    page.redraw()
    assert page.instant_row.isVisibleTo(page)
    ax = page.figure.axes[0]
    assert [t.get_text() for t in ax.get_xticklabels()] == ["0", "L"] and ax.get_xlim() == (0.0, 1.0)
    assert page.instant_slider.maximum() == N_WIN - 1
    line = page._prof["line"]
    page.instant_slider.setValue(30)                            # the curve moves without a new figure
    assert page.figure.axes[0] is ax and page._prof["line"] is line
    f = load_eta(d, "0960")
    xs, ys = line.get_data()
    want = 20 * np.cos(np.pi * xs) * np.sin(2 * np.pi * 1.1 * f.t[30]) + H
    assert np.nanmax(np.abs(ys - want)) < 0.6
    assert f"t = {f.t[30]:.3f} s" in page.instant_label.text()
    out = page.export_data(tmp_path / "p.csv")
    head = out.read_text(encoding="utf-8").splitlines()[0]
    assert "x / L (curve)" in head and "η (mm, curve)" in head and f"t = {f.t[30]:.3f} s" in head
    page.select_view("s_eta")                                   # the space-time map: no instant
    assert not page.instant_row.isVisibleTo(page)
