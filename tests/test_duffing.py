"""Duffing oscillator: branches, fit of ε and γ₁, the messages when no fit is possible, the page."""

import math
import os

import numpy as np
import pytest

from slosh import damping as D
from slosh import duffing as F

C1 = D.participating_mass(500, 400)
A = 0.0064


def _points(eps, gamma, om=np.arange(0.90, 1.0101, 0.005), jump=0.95, noise=0.0, seed=1):
    """Points of the model on the branch an up-sweep / down-sweep experiment would see."""
    lo, up, _ = F.branches(om, eps, gamma, C1, A)
    x = np.where((om >= jump) & np.isfinite(up), up, lo)
    x = np.where(np.isfinite(x), x, up)
    rng = np.random.default_rng(seed)
    return om, x * (1 + noise * rng.standard_normal(om.size))


def test_branches_linear_limit_and_hysteresis():
    om = np.linspace(0.8, 1.2, 401)
    lo, up, mid = F.branches(om, 0.0, 0.01, C1, A)
    lin = C1 * A * om**2 / np.hypot(1 - om**2, 2 * 0.01 * om)
    assert np.allclose(lo, lin) and np.isnan(mid).all()
    lo, up, mid = F.branches(om, -60.0, 0.013, C1, A)
    three = np.isfinite(mid)
    assert three.any() and (om[three] < 1).all()                      # softening: hysteresis left of Ω = 1
    assert (lo[three] < mid[three]).all() and (mid[three] < up[three]).all()
    # every branch satisfies the cubic
    for x, sel in ((lo, np.isfinite(lo)), (up, np.isfinite(up)), (mid, three)):
        r = F.residual([-60.0, 0.013], om[sel], x[sel] ** 2, C1, A)
        assert np.abs(r).max() < 1e-6


def test_phase_and_backbone():
    assert F.phase_deg(1.0, 0.0, 0.0, 0.01) == pytest.approx(90)
    assert F.backbone(np.array([0.0]), -60)[0] == 1.0
    assert F.backbone(np.array([0.05]), -60)[0] < 1 < F.backbone(np.array([0.05]), 60)[0]


@pytest.mark.parametrize("eps, gamma", [(-60.0, 0.013), (4.0, 0.02), (10.0, 0.025)])
def test_fit_recovers_eps_and_gamma(eps, gamma):
    om, x = _points(eps, gamma, jump=0.95 if eps < 0 else 1.03)
    r = F.fit(om, x, C1, A, 7.8, 0.5)
    assert r.valid, r.message()
    assert r.eps == pytest.approx(eps, rel=1e-3, abs=1e-3) and r.gamma == pytest.approx(gamma, rel=1e-3)
    assert r.err_rel < 0.1 and "ε =" in r.message()
    assert r.kind.startswith("softening" if eps < 0 else "hardening")
    assert r.delta == pytest.approx(gamma * 7.8) and r.ell == pytest.approx(eps * 7.8**2 / 0.25)


def test_noisy_points_give_a_confidence_interval():
    om, x = _points(-60.0, 0.013, noise=0.02)
    r = F.fit(om, x, C1, A)
    assert r.valid and abs(r.eps + 60) < 3 * r.eps_ci95 and r.eps_ci95 > 0


def test_messages_when_no_fit_is_possible():
    om, x = _points(-60.0, 0.013)
    r = F.fit(om[:3], x[:3], C1, A)
    assert not r.valid and "only 3 points" in r.message()
    r = F.fit(om, x, C1, float("nan"))
    assert not r.valid and "forcing amplitude" in r.message()
    lin_om = np.linspace(0.9, 1.1, 15)
    _om, xl = _points(0.0, 0.02, om=lin_om, jump=2.0, noise=0.03, seed=3)
    r = F.fit(lin_om, xl, C1, A)                                  # nearly linear and noisy: ε undetermined
    assert not r.valid and "not determined" in r.message() and "No valid Duffing fit" in r.message()
    r = F.fit(om, x, C1, A, fit_gamma=False)                     # a fixed γ₁ is needed
    assert not r.valid and "fixed γ₁" in r.message()
    r = F.fit(om, x, C1, A, fit_gamma=False, gamma0=0.013)
    assert r.valid and r.eps == pytest.approx(-60, rel=1e-3)


def test_page_shows_eps_or_a_message(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import sys
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *e: errors.append(e))
    monkeypatch.setattr("slosh.gui.processing._settings", lambda: QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))
    om, x = _points(-60.0, 0.013)
    good = tmp_path / "good"
    good.mkdir()
    np.savetxt(good / "response_cm_x.dat", np.column_stack([om, x * 100, 0.01 * x * 100]))
    ph = -F.phase_deg(om, x, -60, 0.013)
    np.savetxt(good / "response_phase.dat", np.column_stack([om, ph, np.full(om.size, 0.5)]))
    from slosh.gui.duffing_page import DuffingPage
    p = DuffingPage()
    p.show()
    p.set_folder(good)
    p.A.setValue(0.64)
    app.processEvents()
    assert p.eps_label.text().startswith("ε = -60") and "softening" in p.details.text()
    p.tabs.setCurrentIndex(1)
    app.processEvents()
    for i in range(3, p.point_list.count()):                     # leave out all but 3 points
        p.point_list.item(i).setCheckState(Qt.Unchecked)
    app.processEvents()
    assert p.eps_label.text() == "No valid Duffing fit" and "points" in p.details.text()
    p.set_folder(tmp_path / "nothing")
    assert p.eps_label.text() == "No response curve"
    p.hide()
    assert not errors, errors[0][1]
