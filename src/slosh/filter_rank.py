"""``slosh filters``: ranks the surface filters and video decoders on a video.

No labelled frames are needed: each (decoder, filter) pair is run on a few
pairs of consecutive frames spread over the time window of the run, and is
scored by what a good surface detection looks like:

* **coverage** — fraction of the columns (between the walls) where the
  gradient passes the threshold, i.e. a surface was found;
* **smoothness** — 1 − fraction of the columns more than ``OUTLIER_PX`` away
  from the moving median of the profile (a real surface is continuous;
  noise, reflections and bubbles make isolated spikes);
* **contrast** — how far the chosen edge stands above the gradient noise of
  its column (peak / robust spread, MAD), turned into 0–1 by
  ``1 − exp(−snr / SNR_SCALE)``;
* **stability** — between two consecutive frames the profile moves like the
  consensus surface (below) moves: ``exp(−jitter / JITTER_PX)`` with the mean
  over the columns of |Δrow − Δrow of the consensus| (the real motion of the
  wave is not counted as noise);
* **agreement** — distance to the consensus surface, ``exp(−dist / AGREE_PX)``
  with the mean distance over the columns (each column capped at ``CAP_PX``).
  The consensus is the per-column median over the *filters* that found a
  surface, one vote each (each filter's own profile is the median over its
  decoders). It catches a filter that locks smoothly and stably on the wrong
  edge (a tank rim, a shadow line).

A few pixels of disagreement are often only *which side of the same edge* a
filter marks: on 064_4000/0945 a dark meniscus line ~5 px thick lies along the
surface; ``V_drop`` marks its top, ``S_rise``/``B_drop`` its middle. That
constant offset cancels in the results (y_ref is measured with the same
filter), so *agreement* ignores a constant offset of each profile up to
``OFFSET_TOL_PX`` and measures the difference of shape (plus the offset beyond
that tolerance, i.e. another edge).

``score`` = product of the five (1 = perfect). The first frame of each pair
searches the whole ROI height (as the first frame of ``slosh run``); the
second one the usual ±search_window around it. The columns are those between
the walls of the calibration, minus a margin for the motion of the tank (the
dots are not tracked here), or the central 80 % of the ROI without one.

The table is the basis for an automatic choice (machine learning) later: one
row per video × decoder × filter, with every component.
"""

from __future__ import annotations

import csv
import math
import time
import warnings
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import numpy as np

from .matlab_compat import movmean_axis0, movmedian
from .surface import MODES, SurfaceParams, detect_surface, parse_mode
from .video import DECODERS, Region, VideoSource

OUTLIER_PX = 3.0            # 4–5 px spikes into the dark meniscus line count as defects (064_4000/0945)
SNR_SCALE = 8.0
JITTER_PX = 3.0
CAP_PX = 100.0              # a column further than this counts as this far
AGREE_PX = 15.0
OFFSET_TOL_PX = 5.0         # a constant offset up to this is the side of the same edge, not an error
TANK_MARGIN = 0.08          # fraction of the wall-to-wall width kept off each wall (tank motion)


@dataclass
class PairScore:
    freq: str
    decoder: str
    filter: str
    coverage: float = 0.0
    smoothness: float = 0.0
    snr: float = 0.0
    jitter_px: float = math.nan
    agreement_px: float = math.nan
    score: float = 0.0
    note: str = ""
    profiles: list = field(default_factory=list, repr=False)   # (frame 1, frame 2) profiles, for the consensus

    def components(self) -> dict:
        return {
            "coverage": self.coverage,
            "smoothness": self.smoothness,
            "contrast": 1 - math.exp(-self.snr / SNR_SCALE) if np.isfinite(self.snr) else 0.0,
            "stability": math.exp(-self.jitter_px / JITTER_PX) if np.isfinite(self.jitter_px) else 0.0,
            "agreement": math.exp(-self.agreement_px / AGREE_PX) if np.isfinite(self.agreement_px) else 0.0,
        }

    def row(self) -> dict:
        d = {k: v for k, v in asdict(self).items() if k != "profiles"}
        d.update({f"c_{k}": v for k, v in self.components().items()})
        return d


def default_filters(cfg) -> list[str]:
    """Every gradient filter (``color_*`` only when the config has the two colours)."""
    out = [m for m in MODES if parse_mode(m)[1] != "zero_cross"]
    if cfg.liquid_rgb is None or cfg.air_rgb is None:
        out = [m for m in out if not m.startswith("color_")]
    return out


def available_decoders() -> list[str]:
    try:
        import av  # noqa: F401
        return list(DECODERS)
    except ImportError:
        return ["opencv"]


def columns(cfg, cal, roi_w: int, roi_x0: int) -> tuple[int, int]:
    """Columns searched (0-based, inclusive): between the walls at rest minus a margin."""
    if cal is None:
        return int(0.1 * roi_w), int(0.9 * roi_w) - 1
    mid = cal.rest_center_x - roi_x0
    left, right = mid + cal.offset_l, mid + cal.offset_r
    m = max(cfg.wall_margin_px, TANK_MARGIN * (right - left))
    col_l, col_r = int(round(max(0, left + m))), int(round(min(roi_w - 1, right - m)))
    if col_r - col_l < 20:
        return int(0.1 * roi_w), int(0.9 * roi_w) - 1
    return col_l, col_r


def sample_frames(run, fps: float, n_frames: int, n: int) -> list[int]:
    """``n`` first frames (1-based) of the pairs, spread over the run's time window."""
    fs = max(1, round(run.t_start * fps))
    fe = min(n_frames - 1, round(run.t_end * fps))
    if fe <= fs:
        fe = min(n_frames - 1, fs + 1)
    return sorted({int(round(k)) for k in np.linspace(fs, fe - 1, n)})


def _snr(roi_rgb, col_l, col_r, profile, ymb, p: SurfaceParams) -> float:
    """Median over the columns of |gradient at the detected row| / (1.4826·MAD of the column)."""
    cols = np.arange(col_l, col_r + 1)
    ok = np.isfinite(profile[cols])
    if not ok.any():
        return 0.0
    from .surface import detection_channel
    C = detection_channel(roi_rgb[:ymb, col_l:col_r + 1], p.mode, p.liquid_rgb, p.air_rgb)
    S = movmean_axis0(np.asarray(C, np.float32), p.movmean_w)
    G = np.zeros_like(S)
    G[1:-1] = 0.5 * (S[2:] - S[:-2])
    G = G[5:-5]                                       # no edge rows
    quantum = 0.5 / (255.0 * p.movmean_w)             # smallest gradient step of an 8-bit channel: noise floor
    med = np.median(G, axis=0)
    mad = 1.4826 * np.median(np.abs(G - med), axis=0)
    rows = np.clip(np.nan_to_num(profile[cols]).astype(int) - 5, 0, G.shape[0] - 1)
    peak = np.abs(G[rows, np.arange(cols.size)] - med)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = peak / np.maximum(mad, quantum)
    return float(np.median(r[ok]))


def _smoothness(profile) -> float:
    p = profile[np.isfinite(profile)]
    if p.size < 25:
        return 0.0
    return float(np.mean(np.abs(p - movmedian(p, 21)) <= OUTLIER_PX))


def rank_video(cfg, cal, run, decoders, filters, n_pairs=8, log=print, stop=None) -> list[PairScore]:
    """Scores every (decoder, filter) on ``n_pairs`` pairs of frames of ``run``."""
    roi = cfg.roi_for(run.freq)
    ymb = min(cfg.y_max_for(run.freq), roi.h)
    col_l, col_r = columns(cfg, cal, roi.w, roi.x0)
    n_cols = col_r - col_l + 1
    y_ref = cal.y_ref if cal is not None else ymb / 2
    out: list[PairScore] = []
    for dec in decoders:
        t0 = time.perf_counter()
        try:
            vs = VideoSource(run.video, dec, Region.union(roi))
        except Exception as e:  # noqa: BLE001 — e.g. PyAV missing: reported, the others go on
            log(f"  {dec}: cannot read the video ({e})")
            continue
        try:
            starts = sample_frames(run, vs.fps, vs.n_frames, n_pairs)
            pairs = []
            for k in starts:
                fr = [roi.crop(f)[:ymb, :, ::-1].copy() for _, f in vs.frames(k, k + 1, "seek")]
                if len(fr) == 2:
                    pairs.append(fr)
                if stop is not None and stop():
                    return out
        finally:
            vs.close()
        for flt in filters:
            ps = PairScore(run.freq, dec, flt)
            sp = SurfaceParams(mode=flt, search_window=cfg.search_window, threshold=cfg.threshold
                               if flt == cfg.filter_mode else None, liquid_rgb=cfg.liquid_rgb, air_rgb=cfg.air_rgb)
            sp_first = replace(sp, search_window=max(cfg.search_window, ymb))   # whole ROI height
            cov, smo, snr = [], [], []
            try:
                for a, b in pairs:
                    pa = detect_surface(a, col_l, col_r, np.full(roi.w, np.nan), y_ref, ymb, sp_first)
                    pb = detect_surface(b, col_l, col_r, pa, y_ref, ymb, sp)
                    seg_a, seg_b = pa[col_l:col_r + 1], pb[col_l:col_r + 1]
                    cov.append((np.isfinite(seg_a).sum() + np.isfinite(seg_b).sum()) / (2 * n_cols))
                    smo.append(_smoothness(seg_a))
                    snr.append(_snr(a, col_l, col_r, pa, ymb, sp))
                    ps.profiles.append((seg_a, seg_b))
            except ValueError as e:
                ps.note = str(e)
            if cov:
                ps.coverage, ps.smoothness, ps.snr = float(np.mean(cov)), float(np.mean(smo)), float(np.median(snr))
            out.append(ps)
            if stop is not None and stop():
                return out
        log(f"  {dec}: {len(pairs)} frame pairs, {len(filters)} filters ({time.perf_counter() - t0:.0f} s)")
    _agreement(out)
    return out


def _agreement(scores: list[PairScore]) -> None:
    """Distance of each pair to the consensus surface, then the score."""
    good = [s for s in scores if s.profiles and s.coverage >= 0.5]
    if good:
        n = min(len(s.profiles) for s in good)
        # One vote per filter: the same filter read by 4 decoders (nearly the same
        # profile) would otherwise count 4 times and pull the median towards it.
        votes: dict[str, list] = {}
        for s in good:
            votes.setdefault(s.filter, []).append(np.array(s.profiles[:n], float))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)          # all-NaN columns
            per_filter = np.array([np.nanmedian(np.array(v), axis=0) for v in votes.values()])
            consensus = np.nanmedian(per_filter, axis=0)             # sample × frame × column
        for s in scores:
            if not s.profiles:
                continue
            m = min(n, len(s.profiles))
            p = np.array(s.profiles[:m], float)
            diff = p - consensus[:m]                                 # sample × frame × column
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                offset = np.nanmedian(diff, axis=-1, keepdims=True)  # constant offset of each profile
            # shape difference + the part of the offset beyond OFFSET_TOL_PX (another edge)
            d = np.abs(diff - offset) + np.maximum(np.abs(offset) - OFFSET_TOL_PX, 0)
            d = np.minimum(d, CAP_PX)
            s.agreement_px = float(np.nanmean(d)) if np.isfinite(d).any() else math.nan
            move = (p[:, 1] - p[:, 0]) - (consensus[:m, 1] - consensus[:m, 0])
            move = np.minimum(np.abs(move), CAP_PX)
            s.jitter_px = float(np.nanmean(move)) if np.isfinite(move).any() else math.nan
    for s in scores:
        s.score = float(np.prod(list(s.components().values())))
        s.profiles = []


def combine(per_video: dict[str, list[PairScore]]) -> list[tuple[str, str, float, float]]:
    """Overall ranking: (decoder, filter, mean score, worst score) over the videos."""
    acc: dict[tuple[str, str], list[float]] = {}
    for scores in per_video.values():
        for s in scores:
            acc.setdefault((s.decoder, s.filter), []).append(s.score)
    rows = [(d, f, float(np.mean(v)), float(np.min(v))) for (d, f), v in acc.items()]
    return sorted(rows, key=lambda r: (-r[2], -r[3]))


def table(scores: list[PairScore], top: int, current: tuple[str, str] | None = None) -> str:
    """Text table of the best ``top`` pairs (+ the configured pair if it is lower)."""
    ranked = sorted(scores, key=_order)
    head = f"  {'#':>3}  {'decoder':<7} {'filter':<14} {'score':>5}  {'cover':>5} {'smooth':>6} " \
           f"{'snr':>5} {'jitter':>6} {'agree':>6}"
    lines = [head]
    for i, s in enumerate(ranked, 1):
        mine = current is not None and (s.decoder, s.filter) == current
        if i > top and not mine:
            continue
        lines.append(f"  {i:>3}  {s.decoder:<7} {s.filter:<14} {s.score:5.2f}  {s.coverage:5.2f} "
                     f"{s.smoothness:6.2f} {s.snr:5.1f} {_px(s.jitter_px)} {_px(s.agreement_px)}"
                     + ("   ← configuration" if mine else "") + (f"   ({s.note})" if s.note else ""))
    return "\n".join(lines)


def _order(s: PairScore):
    """Score first; ties (common on clean videos) by agreement, then stability."""
    big = lambda v: v if np.isfinite(v) else math.inf   # noqa: E731
    return (-round(s.score, 3), big(s.agreement_px), big(s.jitter_px), s.filter, s.decoder)


def _px(v) -> str:
    return f"{v:6.1f}" if np.isfinite(v) else "     —"


def write_csv(path: Path, per_video: dict[str, list[PairScore]]) -> Path:
    rows = [s.row() for scores in per_video.values() for s in scores]
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["freq"])
        w.writeheader()
        w.writerows(rows)
    return path


def pick_runs(cfg, freqs=None, all_videos=False):
    """The runs to rank: ``freqs``; else all (``all_videos``); else three spread over the series."""
    runs = [r for r in cfg.runs if r.video.is_file()]
    if freqs:
        return [r for r in cfg.runs if r.freq in freqs]
    if all_videos or len(runs) <= 3:
        return runs
    return [runs[0], runs[len(runs) // 2], runs[-1]]
