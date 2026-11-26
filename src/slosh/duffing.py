"""Duffing oscillator fitted to the response curve of the CM (no Qt).

Model (Bäuerlein & Avila 2021, eq. 4.9), Ω = f / f₁, X the CM / w::

    X'' + 2γ₁X' + X + ε X³ = c₁ A Ω² cos(Ωt)

Harmonic balance (X ≈ X̂ cos(Ωt − φ)) gives a cubic in u = X̂²::

    (9/16) ε² u³ + (3/2) ε (1 − Ω²) u² + [(1 − Ω²)² + (2γ₁Ω)²] u − (c₁AΩ²)² = 0

whose real positive roots are the branches of the response curve (lower,
upper and the unstable middle one inside the hysteresis), and the phase lag
tan φ = 2γ₁Ω / (1 − Ω² + ¾ ε X̂²). The backbone (peaks for γ → 0) is
Ω² = 1 + ¾ ε X̂². ε < 0: softening (the peak bends to the left), ε > 0:
hardening.

The fit (port of ``ajustar_duffing.m`` / ``FIT_EPS_ALTURAS.m``):

* ε and γ₁ together — the height of the peak, X̂ ≈ c₁A / (2γ₁), is set by the
  damping alone, so a fixed (free-decay) γ₁ would push the error into ε;
* implicit residual: the cubic evaluated AT the measured points, divided by
  the forcing², r_k = (a₃u³ + a₂u² + a₁u) / (c₁AΩ²)² − 1 — smooth, no branch
  to choose;
* multistart over a grid of seeds (ε, γ₁) within bounds;
* 95 % confidence interval of ε from the Jacobian at the optimum;
* validity: the fit is refused (and the reason given) when it did not
  converge, a parameter sits on its bound, the mean relative error of the
  amplitudes is above ``ERR_MAX`` %, or the 95 % interval of ε crosses zero
  and is wider than |ε| (ε not determined by the data), or there are too
  few points.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

EPS_BOUNDS = (-500.0, 200.0)
GAMMA_BOUNDS = (1e-4, 0.5)
EPS_SEEDS = (-200, -100, -50, -20, -5, 0, 5, 20, 50)
GAMMA_SEEDS = (0.005, 0.01, 0.02, 0.05, 0.1)
ERR_MAX = 15.0            # % mean relative error of the amplitudes tolerated
MIN_POINTS = 4


# =========================================================================
# model
# =========================================================================
def cubic_coefficients(omega, eps, gamma, c1, A):
    om = np.asarray(omega, float)
    a3 = np.full_like(om, 9 / 16 * eps**2)
    a2 = 1.5 * eps * (1 - om**2)
    a1 = (1 - om**2) ** 2 + (2 * gamma * om) ** 2
    a0 = -(c1 * A * om**2) ** 2
    return a3, a2, a1, a0


def branches(omega, eps: float, gamma: float, c1: float, A: float):
    """(lower, upper, middle) amplitude X̂ of each Ω (NaN where a branch does
    not exist). Port of ``duffing_raizes.m``: inside the hysteresis there are
    three positive roots; on the left of it the only root is the lower branch,
    on the right the upper one."""
    om = np.asarray(omega, float)
    n = om.size
    lo, up, mid = np.full(n, np.nan), np.full(n, np.nan), np.full(n, np.nan)
    a3, a2, a1, a0 = cubic_coefficients(om, eps, gamma, c1, A)
    roots: list[np.ndarray] = []
    for i in range(n):
        if abs(eps) < 1e-12:
            u = -a0[i] / a1[i]
            roots.append(np.array([math.sqrt(max(0.0, u))]))
            continue
        r = np.roots([a3[i], a2[i], a1[i], a0[i]])
        tol = 1e-7 * (np.abs(r).max() + 1)
        rr = np.sort(r[np.abs(r.imag) < tol].real)
        roots.append(np.sqrt(rr[rr > 0]))
    three = [i for i, r in enumerate(roots) if r.size == 3]
    if not three:
        for i, r in enumerate(roots):
            if r.size:
                lo[i] = up[i] = r[0]
        return lo, up, mid
    iL, iR = min(three), max(three)
    for i, r in enumerate(roots):
        if r.size == 3:
            lo[i], mid[i], up[i] = r
        elif r.size == 2:
            lo[i], up[i] = r
        elif r.size == 1:
            if i < iL:
                lo[i] = r[0]
            elif i > iR:
                up[i] = r[0]
            elif i > 0 and np.isfinite(lo[i - 1]) and np.isfinite(up[i - 1]):
                if abs(r[0] - lo[i - 1]) < abs(r[0] - up[i - 1]):
                    lo[i] = r[0]
                else:
                    up[i] = r[0]
            else:
                lo[i] = r[0]
    return lo, up, mid


def phase_deg(omega, x_hat, eps: float, gamma: float):
    """Phase lag φ (degrees, 0…180) of the response X̂ at Ω (harmonic balance)."""
    om = np.asarray(omega, float)
    x = np.asarray(x_hat, float)
    return np.degrees(np.arctan2(2 * gamma * om, 1 - om**2 + 0.75 * eps * x**2))


def backbone(x_hat, eps: float):
    """Ω of the peaks (γ → 0) for the amplitudes X̂ (NaN where Ω² < 0)."""
    s = 1 + 0.75 * eps * np.asarray(x_hat, float) ** 2
    return np.where(s > 0, np.sqrt(np.clip(s, 0, None)), np.nan)


def residual(p, omega, u, c1, A, gamma_fixed=None):
    eps = p[0]
    gamma = p[1] if gamma_fixed is None else gamma_fixed
    a3, a2, a1, a0 = cubic_coefficients(omega, eps, gamma, c1, A)
    return (a3 * u**3 + a2 * u**2 + a1 * u) / (-a0) - 1


# =========================================================================
# fit
# =========================================================================
@dataclass
class DuffingFit:
    eps: float = math.nan
    gamma: float = math.nan
    eps_ci95: float = math.nan          # half width
    gamma_ci95: float = math.nan
    delta: float = math.nan             # γ₁·ω₁ (1/s)
    ell: float = math.nan               # ε ω₁² / w² (1/(m² s²))
    cost: float = math.nan              # Σ r²
    err_rel: float = math.nan           # mean |X̂_model − X̂| / X̂ (%)
    converged: bool = False
    valid: bool = False
    reasons: list[str] = field(default_factory=list)
    x_pred: np.ndarray = field(default_factory=lambda: np.empty(0))
    n: int = 0
    c1: float = math.nan
    A: float = math.nan
    omega1: float = math.nan

    @property
    def kind(self) -> str:
        if not math.isfinite(self.eps):
            return ""
        if self.valid and math.isfinite(self.eps_ci95) and abs(self.eps) <= self.eps_ci95:
            return "weakly nonlinear (ε compatible with 0)"
        return "softening (peak bent to the left)" if self.eps < 0 else "hardening (peak bent to the right)"

    def message(self) -> str:
        """One line for the user: the result, or why there is none."""
        if not self.reasons and self.valid:
            return f"ε = {self.eps:.3g} ± {self.eps_ci95:.2g} (95 %) — {self.kind}"
        return "No valid Duffing fit: " + "; ".join(self.reasons)


def fit(omega, x_hat, c1: float, A: float, omega1: float = math.nan, width_m: float = math.nan, *,
        fit_gamma: bool = True, gamma0: float | None = None, eps_bounds=EPS_BOUNDS, gamma_bounds=GAMMA_BOUNDS,
        eps_seeds=EPS_SEEDS, gamma_seeds=GAMMA_SEEDS, err_max: float = ERR_MAX) -> DuffingFit:
    """Fits ε (and γ₁) to the points (Ω, X̂) — X̂ as a fraction of w, A as a
    fraction of w. Never raises: a fit that is not possible comes back with
    ``valid = False`` and the reasons."""
    from scipy.optimize import least_squares

    out = DuffingFit(c1=c1, A=A, omega1=omega1)
    om, x = np.asarray(omega, float), np.asarray(x_hat, float)
    ok = np.isfinite(om) & np.isfinite(x) & (x > 0) & (om > 0)
    om, x = om[ok], x[ok]
    out.n = int(om.size)
    npar = 2 if fit_gamma else 1
    if not fit_gamma and not (gamma0 and gamma0 > 0):
        out.reasons.append("a fixed γ₁ must be given when γ₁ is not fitted")
        return out
    if not (A > 0 and c1 > 0):
        out.reasons.append("the forcing amplitude A is unknown")
        return out
    if out.n < max(MIN_POINTS, npar + 2):
        out.reasons.append(f"only {out.n} points (at least {max(MIN_POINTS, npar + 2)} are needed)")
        return out
    u = x**2
    gfix = None if fit_gamma else gamma0
    lb = [eps_bounds[0]] + ([gamma_bounds[0]] if fit_gamma else [])
    ub = [eps_bounds[1]] + ([gamma_bounds[1]] if fit_gamma else [])
    best = None
    for e0 in eps_seeds:
        for g0 in (gamma_seeds if fit_gamma else (None,)):
            x0 = [e0] + ([g0] if fit_gamma else [])
            x0 = np.clip(x0, np.array(lb) + 1e-9, np.array(ub) - 1e-9)
            try:
                r = least_squares(residual, x0, bounds=(lb, ub), args=(om, u, c1, A, gfix),
                                  xtol=1e-12, ftol=1e-12, gtol=1e-12, max_nfev=2000)
            except (ValueError, FloatingPointError):
                continue
            cost = float(np.sum(r.fun**2))
            if best is None or cost < best[0]:
                best = (cost, r)
    if best is None:
        out.reasons.append("the optimiser failed for every starting point")
        return out
    cost, r = best
    out.cost = cost
    out.converged = bool(r.success)
    out.eps = float(r.x[0])
    out.gamma = float(r.x[1]) if fit_gamma else float(gamma0)
    if math.isfinite(omega1):
        out.delta = out.gamma * omega1
        if math.isfinite(width_m) and width_m > 0:
            out.ell = out.eps * omega1**2 / width_m**2

    # amplitudes of the model at the points: the stable branch closest to each point
    lo, up, _ = branches(om, out.eps, out.gamma, c1, A)
    pred = np.full(om.size, np.nan)
    for k in range(om.size):
        c = [v for v in (lo[k], up[k]) if np.isfinite(v)]
        if c:
            pred[k] = min(c, key=lambda v: abs(v - x[k]))
    out.x_pred = pred
    out.err_rel = float(np.nanmean(np.abs(pred - x) / (x + 1e-12)) * 100) if np.isfinite(pred).any() else math.nan

    # 95 % confidence interval from the Jacobian of the same residual
    J = r.jac
    dof = om.size - npar
    if dof > 0:
        try:
            JtJ = J.T @ J
            if np.linalg.cond(JtJ) < 1e14:
                from scipy.stats import t as student
                cov = cost / dof * np.linalg.inv(JtJ)
                tq = float(student.ppf(0.975, dof))
                out.eps_ci95 = tq * math.sqrt(max(cov[0, 0], 0.0))
                if fit_gamma:
                    out.gamma_ci95 = tq * math.sqrt(max(cov[1, 1], 0.0))
        except (np.linalg.LinAlgError, ValueError):
            pass

    # validity (FIT_EPS_ALTURAS.m)
    def at_bound(v, b):
        return any(abs(v - bb) < 1e-3 * max(1.0, abs(bb)) for bb in b)
    if not out.converged:
        out.reasons.append("the optimiser did not converge")
    if at_bound(out.eps, eps_bounds):
        out.reasons.append(f"ε = {out.eps:.3g} sits on the search limit {eps_bounds}")
    if fit_gamma and at_bound(out.gamma, gamma_bounds):
        out.reasons.append(f"γ₁ = {out.gamma:.3g} sits on the search limit {gamma_bounds}")
    if not (out.err_rel <= err_max):
        out.reasons.append(f"the model misses the points (mean error {out.err_rel:.0f} % > {err_max:g} %)")
    if math.isfinite(out.eps_ci95) and (out.eps - out.eps_ci95) * (out.eps + out.eps_ci95) < 0 \
            and 2 * out.eps_ci95 > abs(out.eps):
        out.reasons.append(f"ε = {out.eps:.3g} ± {out.eps_ci95:.2g} is not determined by the points "
                           "(its 95 % interval includes 0)")
    out.valid = not out.reasons
    return out


def forcing_amplitude(points) -> float:
    """Median tank amplitude (fraction of w) of the forced runs
    (:class:`slosh.damping.EffectivePoint` list)."""
    a = [p.a_pct for p in points if math.isfinite(p.a_pct)]
    return float(np.median(a)) / 100 if a else math.nan
