"""Two series side by side on the Results page: the difference to a reference.

No Qt: tested on its own. Every curve of the plot that is not of the
reference set is compared with the matching curve of the reference (same
frequency / file and same sub-curve, e.g. crests with crests; a table
from elsewhere, which has its own column names, with the only curve of the
reference when there is one). The reference is interpolated linearly at the
x of the other curve, inside its own range (outside: NaN, never
extrapolated); where both have the same x, as two runs of the same
frequencies, this is the value itself. The error of the difference is
√(err_ref² + err²) where both have one.
"""

from __future__ import annotations

from ..i18n import tr

from dataclasses import dataclass

import numpy as np

from .results_data import Curve


@dataclass
class Difference:
    x: np.ndarray
    d: np.ndarray                    # curve − reference
    err: np.ndarray | None
    curve: Curve                     # the compared curve (colour, label…)
    ref: Curve
    n: int                           # points compared
    mean: float
    rms: float
    max_abs: float
    rel_rms_pct: float               # rms / rms of the reference over the same points (%)

    def describe(self, unit: str) -> str:
        if not self.n:
            return tr("{v}: no common range with the reference").format(v=self.curve.label or 'curve')
        rel = tr(" ({rel_rms_pct:.1f} % of the reference)").format(rel_rms_pct=self.rel_rms_pct) if np.isfinite(self.rel_rms_pct) else ""
        return (tr("{v} − reference:  {n} points  ·  mean {mean:+.4g}{unit}  ·  rms {rms:.4g}{unit}{rel}  ·  max |Δ| {max_abs:.4g}{unit}").format(v=self.curve.label or 'curve', n=self.n, mean=self.mean, unit=unit, rms=self.rms, rel=rel, max_abs=self.max_abs))


def _interp_ref(ref: Curve, x: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
    rx, ry = np.asarray(ref.x, float), np.asarray(ref.y, float)
    ok = np.isfinite(rx) & np.isfinite(ry)
    rx, ry = rx[ok], ry[ok]
    re = None if ref.err is None else np.asarray(ref.err, float)[ok]
    out = np.full(x.shape, np.nan)
    out_e = None if re is None else np.full(x.shape, np.nan)
    if rx.size < 1:
        return out, out_e
    o = np.argsort(rx, kind="stable")
    rx, ry = rx[o], ry[o]
    inside = (x >= rx[0]) & (x <= rx[-1])
    if rx.size == 1:
        inside &= np.isclose(x, rx[0])
        out[inside] = ry[0]
    else:
        out[inside] = np.interp(x[inside], rx, ry)
    if re is not None:
        re = re[o]
        e = np.where(np.isfinite(re), re, np.nan)
        out_e[inside] = np.interp(x[inside], rx, e) if rx.size > 1 else e[0]
    return out, out_e


def _match(c: Curve, refs: list[Curve]) -> Curve | None:
    same = [r for r in refs if r.item == c.item and r.sub == c.sub]
    if same:
        return same[0]
    same_item = [r for r in refs if r.item == c.item]
    if len(same_item) == 1:
        return same_item[0]
    return refs[0] if len(refs) == 1 else None


def differences(curves: list[Curve], ref_set: int) -> list[Difference]:
    """The difference of every curve not of set ``ref_set`` to its reference curve (the reference
    may be a table from elsewhere, e.g. the data of a paper)."""
    refs = [c for c in curves if c.set_index == ref_set]
    out = []
    for c in curves:
        if c.set_index == ref_set:
            continue
        r = _match(c, refs)
        if r is None:
            continue
        x = np.asarray(c.x, float)
        y = np.asarray(c.y, float)
        ry, re = _interp_ref(r, x)
        d = y - ry
        err = None
        if c.err is not None and re is not None:
            ce = np.asarray(c.err, float)
            err = np.sqrt(ce ** 2 + re ** 2)
        ok = np.isfinite(d)
        n = int(ok.sum())
        if n:
            mean, rms, mx = float(d[ok].mean()), float(np.sqrt(np.mean(d[ok] ** 2))), float(np.abs(d[ok]).max())
            rr = float(np.sqrt(np.mean(ry[ok] ** 2)))
            rel = 100 * rms / rr if rr > 0 else np.nan
        else:
            mean = rms = mx = rel = np.nan
        out.append(Difference(x, d, err, c, r, n, mean, rms, mx, rel))
    return out
