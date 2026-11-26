"""Damping: free decay fit, effective damping of forced runs, Keulegan, the page."""

import math
import os

import numpy as np
import pytest

from slosh import damping as D
from slosh.physics import natural_frequency

W, H = 500.0, 400.0
F1, W1 = natural_frequency(W, H)


def test_keulegan_reproduces_the_paper():
    zeta, delta = D.keulegan(500, 400, 50)           # Bäuerlein & Avila 2021, eq. 3.1: 5.57e-3, 0.0434 1/s
    assert zeta == pytest.approx(5.57e-3, rel=0.01) and delta == pytest.approx(0.0434, rel=0.01)


def test_participating_mass():
    assert D.participating_mass(500, 400) == pytest.approx(8 * math.tanh(math.pi * 0.8) / (math.pi**3 * 0.8))
    assert D.participating_mass(500, 10000) < D.participating_mass(500, 100)


def _decay_series(delta=0.065, t_stop=10.0, dur=70.0, fps=60.0, noise=0.0, seed=0):
    t = np.arange(1, int(dur * fps) + 1) / fps
    tank = np.where(t < t_stop, 3.2 * np.cos(2 * np.pi * 0.95 * F1 * t), 0.0)
    tau = np.clip(t - t_stop, 0, None)
    x = np.where(t < t_stop, 20 * np.cos(2 * np.pi * 0.95 * F1 * t),
                 20 * np.exp(-delta * tau) * np.cos(W1 * tau))
    x = x + np.random.default_rng(seed).normal(0, noise, t.size)
    return t, x, tank


def test_fit_recovers_the_decay_rate_and_the_stop():
    t, x, tank = _decay_series(noise=0.05)
    fit = D.fit_decay("0950d", t, x, tank, omega1=W1)
    assert fit.ok and fit.delta == pytest.approx(0.065, rel=0.03)
    assert fit.t_off == pytest.approx(10.0, abs=1.2)
    assert fit.r2 > 0.99 and fit.gamma == pytest.approx(0.065 / W1, rel=0.03)
    assert fit.f_peak == pytest.approx(F1, rel=0.01)
    assert fit.delta_pos == pytest.approx(0.065, rel=0.05) and fit.delta_neg == pytest.approx(0.065, rel=0.05)
    assert fit.omega_drive is not None


def test_a_tracking_jump_at_the_end_is_not_the_motor():
    t, x, tank = _decay_series()
    tank = tank.copy()
    tank[-30:] += 1.0                                            # last half second: a jump of the dots
    fit = D.fit_decay("1000d", t, x, tank, omega1=W1)
    assert fit.ok and fit.t_off == pytest.approx(10.0, abs=1.2)


def test_no_decay_when_the_tank_moves_until_the_end():
    t, x, tank = _decay_series(t_stop=1e9)
    fit = D.fit_decay("0955", t, x, tank, omega1=W1)
    assert not fit.ok and "until the end" in fit.note


def test_manual_stop_and_too_few_peaks():
    t, x, tank = _decay_series()
    assert D.fit_decay("x", t, x, None, omega1=W1, t_off=10.0).delta == pytest.approx(0.065, rel=0.03)
    few = D.fit_decay("x", t, x * 1e-3, tank, omega1=W1)
    assert not few.ok and "peaks" in few.note


def _forced_folder(tmp_path, gamma=0.009, A=0.64):
    """Result folder of a linear oscillator with damping ``gamma`` (response files + tank series)."""
    c1 = D.participating_mass(W, H)
    rows_ph, rows_x = [], []
    fps = 60.0
    t = np.arange(1, 1201) / fps
    for om in (0.85, 0.9, 0.95, 1.0, 1.05, 1.1):
        den = math.hypot(1 - om**2, 2 * gamma * om)
        X = c1 * om**2 * A / den                         # % of w
        phi = math.degrees(math.atan2(2 * gamma * om, 1 - om**2))
        rows_ph.append([om, -phi, 0.5])
        rows_x.append([om, X, 0.01 * X])
        code = f"{int(round(om * 1000)):04d}"
        np.savetxt(tmp_path / f"cm_x_{code}.dat", np.column_stack([t, np.zeros_like(t)]))
        np.savetxt(tmp_path / f"tank_{code}.dat", A / 100 * W * np.cos(2 * np.pi * om * F1 * t))
    np.savetxt(tmp_path / "response_phase.dat", rows_ph)
    np.savetxt(tmp_path / "response_cm_x.dat", rows_x)
    return tmp_path


def test_effective_damping_recovers_gamma_of_a_linear_oscillator(tmp_path):
    pts = D.effective_damping(_forced_folder(tmp_path), W, H)
    assert len(pts) == 6
    for p in pts:
        assert p.gamma == pytest.approx(0.009, rel=0.01), p
        assert p.a_pct == pytest.approx(0.64, rel=0.01)
        assert p.delta == pytest.approx(0.009 * W1, rel=0.01)
        assert p.err_gamma > 0


def test_tables_and_codes(tmp_path):
    folder = _forced_folder(tmp_path)
    t, x, tank = _decay_series()
    np.savetxt(folder / "cm_x_1000d.dat", np.column_stack([t, x]))
    np.savetxt(folder / "tank_1000d.dat", tank)
    assert D.decay_codes(folder) == ["1000d"] and D.omega_of_code("1000d") == 1.0
    tt, xx, tk = D.load_series(folder, "1000d")
    fit = D.fit_decay("1000d", tt, xx, tk, omega1=W1, omega_drive=1.0)
    paths = D.save_tables(folder, [fit], D.effective_damping(folder, W, H))
    assert [p.name for p in paths] == ["damping_decay.dat", "damping_effective.dat"]
    assert np.loadtxt(paths[0], ndmin=2)[0, 1] == pytest.approx(0.065, rel=0.03)


def test_page_draws_every_tab(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import sys
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *e: errors.append(e))
    monkeypatch.setattr("slosh.gui.processing._settings", lambda: QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))
    folder = _forced_folder(tmp_path)
    t, x, tank = _decay_series()
    np.savetxt(folder / "cm_x_1000d.dat", np.column_stack([t, x]))
    np.savetxt(folder / "tank_1000d.dat", tank)
    from slosh.gui.damping_page import TABS, DampingPage
    p = DampingPage()
    p.show()
    p.set_folder(folder)
    p.breadth.setValue(50)
    for i in range(len(TABS)):
        p.tabs.setCurrentIndex(i)
        app.processEvents()
    p.quantity.setCurrentIndex(1)
    p.transient.setValue(3.0)                                    # refit
    app.processEvents()
    assert p.decay_list.count() == 1 and "δ₁ = 0.06" in p.decay_list.item(0).text()
    assert "Free decay (1)" in p.summary.text() and "Keulegan" in p.summary.text()
    p.save_tables()
    assert (folder / "damping_decay.dat").is_file() and not (folder / "damping_effective.dat").exists()
    # only the decay video is plotted against Ω: the forced runs of the folder have no decay
    p.tabs.setCurrentIndex(0)
    app.processEvents()
    ax = p.figures["omega"].axes[0]
    xs = sorted({round(float(v), 4) for ln in ax.lines for v in ln.get_xdata() if ln.get_linestyle() == "None"})
    assert xs == [1.0], xs
    (tmp_path / "forced_only").mkdir()
    p.set_folder(_forced_folder(tmp_path / "forced_only"))      # forced runs only: no point, a message
    p.tabs.setCurrentIndex(0)
    app.processEvents()
    assert p.decay_list.count() == 0 and "none in this folder" in p.summary.text()
    assert not any(ln.get_linestyle() == "None" for ln in p.figures["omega"].axes[0].lines)
    p.set_folder(tmp_path / "empty")                             # nothing there: empty plots, no error
    for i in range(len(TABS)):
        p.tabs.setCurrentIndex(i)
        app.processEvents()
    p.hide()
    assert not errors, errors[0][1]
