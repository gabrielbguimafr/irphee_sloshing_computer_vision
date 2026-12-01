"""Tank tracking with the two wall dots (port of detectar_dots_template.m,
detectar_dots.m, extrair_template_dot.m, realce_dot.m and PART 1 of the V12
frame loop).

MATLAB's ``normxcorr2`` is replaced by ``cv2.matchTemplate`` with
``TM_CCOEFF_NORMED`` — the same formula (normalised cross-correlation), only
computed at full-overlap positions ('valid'). It is much faster and avoids
the spurious edge peaks of the 'full' output.

0-based coordinates inside the dot ROI.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np
from scipy import ndimage

from .matlab_compat import prctile, round_half_away

TEMPLATE_HALF = 12        # template = 25×25 px (TPL_HALF of calibrar_paredes.m)
TEMPLATE_MIN_HALF = 6     # below 13×13 the NCC has too little spatial signal


# ---------------------------------------------------------------------------
# Enhancement (realce_dot.m)
# ---------------------------------------------------------------------------
def enhance_dot(rgb: np.ndarray, use: bool = False, method: str = "tophat") -> np.ndarray:
    """2-D image used for template matching. ``rgb`` in RGB order.

    ``use=False`` -> red channel (legacy V12 behaviour).
    ``method``: ``"tophat"`` (projection + local enhancement) or ``"channel"``
    (projection only; the legacy name ``"canal"`` is also accepted).
    Note: MATLAB ``strel('disk',12)`` is a line-based approximation; here the
    exact elliptical disk from OpenCV is used. Recalibrate when switching the
    enhancement on.
    """
    if not use:
        return rgb[..., 0]
    base = np.maximum(rgb[..., 0], rgb[..., 2])
    if method in ("channel", "canal"):
        return base
    se = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (25, 25))
    background = cv2.morphologyEx(base, cv2.MORPH_CLOSE, se)
    return 255 - (background - base)


# ---------------------------------------------------------------------------
# Template extraction (extrair_template_dot.m)
# ---------------------------------------------------------------------------
def extract_template(img: np.ndarray, cx: float, cy: float, half: int = TEMPLATE_HALF,
                     name: str = "?", log=print) -> np.ndarray | None:
    """Square patch centred on the dot, kept SYMMETRIC near the border.

    The radius shrinks when the dot is close to the edge of the dot ROI (the
    template centre must stay on the dot centre, otherwise the tracking is
    biased). Returns None when not even a 13×13 patch fits — the dot ROI must
    then be enlarged. ``cx, cy``: 0-based coordinates in ``img``.
    """
    if not (np.isfinite(cx) and np.isfinite(cy)):
        return None
    H, W = img.shape[:2]
    xc, yc = round_half_away(cx), round_half_away(cy)
    r = min(half, yc, H - 1 - yc, xc, W - 1 - xc)
    if r < TEMPLATE_MIN_HALF:
        log(f"  WARNING: dot {name} at (x={xc}, y={yc}) is too close to the edge of the dot ROI "
            f"({W}×{H}): symmetric radius {r} < {TEMPLATE_MIN_HALF}. No template — enlarge the dot ROI.")
        return None
    if r < half:
        log(f"  WARNING: dot {name} close to the edge of the dot ROI — template reduced to "
            f"{2 * r + 1}×{2 * r + 1} (full size would be {2 * half + 1}×{2 * half + 1}).")
    return img[yc - r : yc + r + 1, xc - r : xc + r + 1].copy()


# ---------------------------------------------------------------------------
# Morphological detection (detectar_dots.m)
# ---------------------------------------------------------------------------
@dataclass
class BlobParams:
    """Options of detectar_dots.m (same defaults)."""
    threshold_method: str = "percentile"   # "percentile" | "fixed"
    threshold_pct: float = 1.0             # darkest 1 % of the half ROI
    threshold_offset: float = 60.0         # "fixed": img < min(img) + offset
    area_min: float = 20
    area_max: float = 600
    eccentricity_max: float = 0.9
    min_region_size: int = 10              # bwareaopen
    max_jump_px: float = 50.0              # max distance from the prior in x


def _blobs(mask: np.ndarray, min_size: int) -> list[dict]:
    """Connected components (8-connectivity) like ``regionprops(imclearborder(
    bwareaopen(mask, min_size)), 'Centroid', 'Area', 'Eccentricity')``.

    Order = MATLAB label order (first pixel in column-major order), which
    decides ties in the choice of the biggest/closest blob. Centroids 0-based.
    """
    lab, n = ndimage.label(mask, structure=np.ones((3, 3), bool))
    if n == 0:
        return []
    H, W = mask.shape
    ys, xs = np.nonzero(lab)
    ids = lab[ys, xs]
    area = np.bincount(ids, minlength=n + 1).astype(float)
    sx = np.bincount(ids, xs, n + 1)
    sy = np.bincount(ids, ys, n + 1)
    border = np.zeros(n + 1, bool)
    border[np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))] = True
    first = np.full(n + 1, np.iinfo(np.int64).max)
    np.minimum.at(first, ids, xs.astype(np.int64) * H + ys)    # column-major linear index
    out = []
    for i in sorted(range(1, n + 1), key=lambda i: first[i]):
        if area[i] < min_size or border[i]:
            continue
        sel = ids == i
        x, y = xs[sel].astype(float), ys[sel].astype(float)
        mx, my = x.mean(), y.mean()
        # second moments of the equivalent ellipse, exactly as regionprops
        dx, dy = x - mx, -(y - my)
        uxx = np.mean(dx * dx) + 1 / 12
        uyy = np.mean(dy * dy) + 1 / 12
        uxy = np.mean(dx * dy)
        common = np.sqrt((uxx - uyy) ** 2 + 4 * uxy ** 2)
        major = 2 * np.sqrt(2) * np.sqrt(uxx + uyy + common)
        minor = 2 * np.sqrt(2) * np.sqrt(max(uxx + uyy - common, 0.0))
        ecc = 2 * np.sqrt(max((major / 2) ** 2 - (minor / 2) ** 2, 0.0)) / major
        out.append({"cx": mx, "cy": my, "area": area[i], "ecc": ecc})
    return out


def _detect_half(img: np.ndarray, last_cx: float, p: BlobParams) -> tuple[float, float, bool]:
    v = img.astype(float)
    if p.threshold_method == "percentile":
        thr = prctile(v.ravel(), p.threshold_pct)
    else:
        thr = float(v.min()) + p.threshold_offset
    blobs = [b for b in _blobs(v < thr, p.min_region_size)
             if p.area_min < b["area"] < p.area_max and b["ecc"] < p.eccentricity_max]
    if not blobs:
        return np.nan, np.nan, False
    if np.isnan(last_cx):
        pick = max(blobs, key=lambda b: b["area"])          # first of the biggest (MATLAB max)
    else:
        pick = min(blobs, key=lambda b: abs(b["cx"] - last_cx))
        if abs(pick["cx"] - last_cx) > p.max_jump_px:
            return np.nan, np.nan, False
    return pick["cx"], pick["cy"], True


def detect_dots_blobs(roi: np.ndarray, last_cx_l: float = np.nan, last_cx_r: float = np.nan,
                      p: BlobParams | None = None):
    """Port of detectar_dots.m: one dark blob per half of the dot ROI.

    Returns ``((cxL, cyL, okL), (cxR, cyR, okR))`` in 0-based coordinates of
    the whole dot ROI. With a prior (``last_cx_*``) the closest blob in x is
    taken (and rejected beyond ``max_jump_px``), otherwise the biggest one.
    """
    p = p or BlobParams()
    hw = roi.shape[1] // 2
    xl, yl, okl = _detect_half(roi[:, :hw], last_cx_l, p)
    lr = last_cx_r - hw if not np.isnan(last_cx_r) else np.nan
    xr, yr, okr = _detect_half(roi[:, hw:], lr, p)
    if okr:
        xr += hw
    return (xl, yl, okl), (xr, yr, okr)


# ---------------------------------------------------------------------------
# Template matching of one dot
# ---------------------------------------------------------------------------
def _parabolic(cm, c0, cp):
    den = cm - 2 * c0 + cp
    if abs(den) > 1e-10:
        d = (cm - cp) / (2 * den)
        if abs(d) < 1:
            return d
    return 0.0


def match_template_local(img, tpl, last_cx, last_cy, sr_x, sr_y, score_min):
    """Returns (cx, cy, score, ok) — sub-pixel centre of the dot in ``img``."""
    if tpl is None or tpl.size == 0:
        return np.nan, np.nan, 0.0, False
    H, W = img.shape
    TH, TW = tpl.shape
    if np.isnan(last_cx) or np.isnan(last_cy):
        x0, y0 = 0, 0
        sr = img
    else:
        x0 = max(0, round_half_away(last_cx) - sr_x)
        x1 = min(W - 1, round_half_away(last_cx) + sr_x)
        y0 = max(0, round_half_away(last_cy) - sr_y)
        y1 = min(H - 1, round_half_away(last_cy) + sr_y)
        sr = img[y0 : y1 + 1, x0 : x1 + 1]
    if sr.shape[0] < TH or sr.shape[1] < TW:
        return np.nan, np.nan, 0.0, False

    c = cv2.matchTemplate(sr.astype(np.float32), tpl.astype(np.float32), cv2.TM_CCOEFF_NORMED)
    c = np.nan_to_num(c, nan=0.0, posinf=0.0, neginf=0.0)
    yp, xp = np.unravel_index(int(np.argmax(c)), c.shape)
    score = float(c[yp, xp])
    if score < score_min:
        return np.nan, np.nan, score, False

    yc = yp + (TH - 1) / 2
    xc = xp + (TW - 1) / 2
    if 0 < yp < c.shape[0] - 1:
        yc += _parabolic(c[yp - 1, xp], c[yp, xp], c[yp + 1, xp])
    if 0 < xp < c.shape[1] - 1:
        xc += _parabolic(c[yp, xp - 1], c[yp, xp], c[yp, xp + 1])
    return xc + x0, yc + y0, score, True


def detect_dots_template(roi, tpl_l, tpl_r, last, sr_x=30, sr_y=20, score_min=0.5):
    """Port of detectar_dots_template.m. ``last`` = (cxL, cyL, cxR, cyR)."""
    hw = roi.shape[1] // 2
    cxL, cyL, cxR, cyR = last
    xl, yl, sl, okl = match_template_local(roi[:, :hw], tpl_l, cxL, cyL, sr_x, sr_y, score_min)
    lcx_r = cxR - hw if not np.isnan(cxR) else np.nan
    xr, yr, sr_, okr = match_template_local(roi[:, hw:], tpl_r, lcx_r, cyR, sr_x, sr_y, score_min)
    if okr:
        xr += hw
    return (xl, yl, okl, sl), (xr, yr, okr, sr_)


# ---------------------------------------------------------------------------
# Stateful tracker (PART 1 of the V12 frame loop)
# ---------------------------------------------------------------------------
@dataclass
class TrackerParams:
    search_radius_x: int = 25
    search_radius_y: int = 20
    score_min: float = 0.6
    max_dot_jump: float = 20.0  # vs. the video's rest position
    max_dot_step: float = 10.0  # between consecutive frames
    acq_radius_x: int = 70
    acq_radius_y: int = 45
    acq_score_min: float = 0.45
    acq_max_dx: float = 150.0
    acq_max_dy: float = 80.0
    # blob detection (detectar_dots.m) when the template loses BOTH dots in a
    # frame, before the position is held; always for a dot without template
    blob_fallback: bool = True
    blob_max_dy: float = 20.0   # the blob centre must stay this close (px) to the last y
    # rotation analysis: the jump gate vs the rest position is replaced by a rigidity
    # gate (a rotation about a far pivot moves the dots more than max_dot_jump)
    max_rigid_change: float = 4.0   # px the distance between the dots may differ from rest


@dataclass
class DotTracker:
    """Dot-tracking state machine of V12, plus a blob fallback.

    rest: rest position from the calibration (ref_*_rest, 0-based).
    prev_anchor: anchor inherited from the previous video (targeted search of
    the acquisition step).

    Each dot is found by template matching when the calibration has its
    template, otherwise by blob detection (``detect_dots_blobs``, the
    morphological method of V12). When the template loses BOTH dots in a
    frame (so neither can be rebuilt from the other), blobs are tried before
    the last position is held. Blob positions go through the same step and
    jump gates as the template ones.
    """

    tpl_l: np.ndarray | None
    tpl_r: np.ndarray | None
    rest: tuple[float, float, float, float]  # cxL, cyL, cxR, cyR
    prev_anchor: tuple[float, float, float, float]
    n_anchor_frames: int
    p: TrackerParams = field(default_factory=TrackerParams)
    log: callable = print
    blob: BlobParams = field(default_factory=BlobParams)
    # rotation analysis: a dot that is lost is rebuilt from the other one along the
    # line of the dots turned by the last angle measured (else: the rest offset, V12)
    rotation: bool = False

    def __post_init__(self):
        cxL, cyL, cxR, cyR = self.rest
        self.last = [cxL, cyL, cxR, cyR]
        self.vid_anchor = [cxL, cyL, cxR, cyR]
        self.ok_prev = [False, False]
        self.reacquired = False
        self.anchor_refined = False
        self.acc = np.zeros(4)
        self.n_acc = 0
        self.dist_x = cxR - cxL
        self.dist_y = cyR - cyL
        # the "invisible line" through the two dots: its angle at rest (image axes, y down)
        self.rest_phi = float(np.arctan2(self.dist_y, self.dist_x))
        self.phi = 0.0               # last angle measured relative to rest (image axes, rad)
        self.measured = False        # both dots really found in this frame (none rebuilt or held)
        self.n_edge = 0              # frames where a dot touched the top / bottom of the dot ROI
        self.n_frames = 0
        self.n_recon = [0, 0]
        self.n_blob = [0, 0]        # frames rescued by the blob fallback, per dot
        self.n_both_lost = 0        # frames where the primary detection lost both dots
        self.n_held = 0             # frames with no dot at all (last position held)
        self.n_rigid = 0            # rotation: frames where a dot broke the distance of rest
        self.has_tpl = [t is not None and np.asarray(t).size > 0 for t in (self.tpl_l, self.tpl_r)]
        if not all(self.has_tpl):
            sides = " and ".join(n for n, h in zip(("left", "right"), self.has_tpl) if not h)
            self.log(f"  Dots: no template for the {sides} dot — blob detection (detectar_dots.m) used for it")

    # -- detection of one dot ---------------------------------------------------
    @staticmethod
    def _half(roi, side):
        hw = roi.shape[1] // 2
        return (roi[:, :hw], 0) if side == 0 else (roi[:, hw:], hw)

    def _blob(self, roi, side, prior_x, prior_y, max_dy):
        """Blob in the dot's half of the ROI, closest in x to ``prior_x`` (the
        biggest one without a prior), rejected beyond ``max_dy`` of ``prior_y``."""
        img, off = self._half(roi, side)
        px = prior_x - off if np.isfinite(prior_x) else np.nan
        x, y, ok = _detect_half(img, px, self.blob)
        if ok and np.isfinite(prior_y) and abs(y - prior_y) > max_dy:
            ok = False
        return (x + off, y, True) if ok else (np.nan, np.nan, False)

    def _detect(self, roi, anc, sr_x, sr_y, score_min, max_dy):
        """Primary detection of both dots: [(x, y, ok, score), ...] (score NaN for a blob)."""
        out = []
        for side, tpl in ((0, self.tpl_l), (1, self.tpl_r)):
            i = 2 * side
            if self.has_tpl[side]:
                img, off = self._half(roi, side)
                lx = anc[i] - off if not np.isnan(anc[i]) else np.nan
                x, y, sc, ok = match_template_local(img, tpl, lx, anc[i + 1], sr_x, sr_y, score_min)
                out.append((x + off if ok else x, y, ok, sc))
            else:
                x, y, ok = self._blob(roi, side, anc[i], anc[i + 1], max_dy)
                out.append((x, y, ok, np.nan))
        return out

    # -- acquisition on the first frame of the video ------------------------
    def _acquire(self, roi, label=""):
        p = self.p
        (xl, yl, okl, sl), (xr, yr, okr, sr) = self._detect(
            roi, tuple(self.prev_anchor), p.acq_radius_x, p.acq_radius_y, p.acq_score_min, p.acq_max_dy)
        mode = "target"
        if not okl or not okr:
            (wxl, wyl, wokl, wsl), (wxr, wyr, wokr, wsr) = self._detect(
                roi, (np.nan,) * 4, p.acq_radius_x, p.acq_radius_y, p.acq_score_min, p.acq_max_dy)
            if not okl and wokl:
                xl, yl, okl, sl = wxl, wyl, wokl, wsl
            if not okr and wokr:
                xr, yr, okr, sr = wxr, wyr, wokr, wsr
            mode = "wide"
        rcxL, rcyL, rcxR, rcyR = self.rest
        if okl and abs(xl - rcxL) < p.acq_max_dx and abs(yl - rcyL) < p.acq_max_dy:
            self.vid_anchor[0:2] = [xl, yl]
            self.prev_anchor = (xl, yl, self.prev_anchor[2], self.prev_anchor[3])
        if okr and abs(xr - rcxR) < p.acq_max_dx and abs(yr - rcyR) < p.acq_max_dy:
            self.vid_anchor[2:4] = [xr, yr]
            self.prev_anchor = (self.prev_anchor[0], self.prev_anchor[1], xr, yr)
        a = self.vid_anchor
        how = ["blob" if not self.has_tpl[0] else f"NCC={sl:.3f}",
               "blob" if not self.has_tpl[1] else f"NCC={sr:.3f}"]
        self.log(
            f"  Dot acquisition [{label}|{mode}]: L {how[0]}@({a[0]:.0f},{a[1]:.0f}) ok={int(okl)} | "
            f"R {how[1]}@({a[2]:.0f},{a[3]:.0f}) ok={int(okr)}"
        )
        self.reacquired = True

    def _gate(self, side, x, ok) -> bool:
        p, i = self.p, 2 * side
        # STEP gate (only while tracking)
        if self.ok_prev[side] and ok and not np.isnan(self.last[i]) and abs(x - self.last[i]) > p.max_dot_step:
            return False
        # JUMP gate vs. the video's rest position (rotation: the rigidity gate in update)
        if (not self.rotation and ok and not np.isnan(self.vid_anchor[i])
                and abs(x - self.vid_anchor[i]) > p.max_dot_jump):
            return False
        return bool(ok)

    def _rigid(self, now, ok) -> None:
        """Rotation analysis: both dots found but not at the distance of rest (the tank is
        rigid) -> the one that moved more since the last frame is dropped (rebuilt from
        the other)."""
        if not (ok[0] and ok[1]) or np.isnan(self.dist_x):
            return
        d = np.hypot(now[2] - now[0], now[3] - now[1])
        if abs(d - np.hypot(self.dist_x, self.dist_y)) <= self.p.max_rigid_change:
            return
        step = [np.hypot(now[2 * s] - self.last[2 * s], now[2 * s + 1] - self.last[2 * s + 1]) for s in (0, 1)]
        bad = int(np.nan_to_num(step[1], nan=np.inf) > np.nan_to_num(step[0], nan=np.inf))
        ok[bad] = False
        self.n_rigid += 1

    # -- one frame ------------------------------------------------------------
    def update(self, roi, label="") -> tuple[float, float, float, float, bool, bool]:
        """Processes one frame. Returns (cxL, cyL, cxR, cyR, okL, okR) after gates/reconstruction."""
        p = self.p
        if not self.reacquired:
            self._acquire(roi, label)

        anc = []
        for side in (0, 1):
            i = 2 * side
            if self.ok_prev[side] and not np.isnan(self.last[i]):
                anc += self.last[i : i + 2]
            elif self.rotation and not np.isnan(self.last[i]):
                # the dots go up and down with the angle: the mean of the first period
                # (vid_anchor) can be farther than the search window, the last position is not
                anc += self.last[i : i + 2]
            elif not np.isnan(self.vid_anchor[i]):
                anc += self.vid_anchor[i : i + 2]
            else:
                anc += self.last[i : i + 2]

        (xl, yl, okl, _), (xr, yr, okr, _) = self._detect(
            roi, tuple(anc), p.search_radius_x, p.search_radius_y, p.score_min, p.blob_max_dy)
        now = [xl, yl, xr, yr]
        ok = [self._gate(0, xl, okl), self._gate(1, xr, okr)]
        if self.rotation:
            self._rigid(now, ok)

        # BLOB FALLBACK: both dots lost, so neither can be rebuilt from the other
        fallback = [False, False]
        if not ok[0] and not ok[1]:
            self.n_both_lost += 1
            if p.blob_fallback:
                for side in (0, 1):
                    if not self.has_tpl[side]:
                        continue                       # already searched by blob
                    i = 2 * side
                    x, y, okb = self._blob(roi, side, anc[i], anc[i + 1], p.blob_max_dy)
                    if self._gate(side, x, okb):
                        now[i : i + 2] = [x, y]
                        ok[side] = fallback[side] = True
                        self.n_blob[side] += 1

        recon = [False, False]
        # both found: the angle of the line of the dots (before any rebuilding). A dot
        # at the top / bottom of the dot ROI is held there by the search window: its
        # height (and the angle) would stop following the tank, so no angle then.
        edge = any(ok[side] and self._at_edge(side, now[2 * side + 1], roi.shape[0]) for side in (0, 1))
        self.n_edge += edge
        self.measured = bool(ok[0] and ok[1]) and not edge
        if self.measured:
            phi = np.arctan2(now[3] - now[1], now[2] - now[0]) - self.rest_phi
            self.phi = float((phi + np.pi) % (2 * np.pi) - np.pi)
        dx, dy = self.dist_x, self.dist_y
        if self.rotation and self.phi:
            c, s = np.cos(self.phi), np.sin(self.phi)
            dx, dy = c * self.dist_x - s * self.dist_y, s * self.dist_x + c * self.dist_y
        if ok[0] and not ok[1] and not np.isnan(self.dist_x):
            now[2], now[3] = now[0] + dx, now[1] + dy
            ok[1] = recon[1] = True
        elif ok[1] and not ok[0] and not np.isnan(self.dist_x):
            now[0], now[1] = now[2] - dx, now[3] - dy
            ok[0] = recon[0] = True

        self.n_frames += 1
        self.n_recon[0] += recon[0]
        self.n_recon[1] += recon[1]
        if not ok[0] and not ok[1]:
            self.n_held += 1

        for side in (0, 1):
            if ok[side]:
                self.last[2 * side : 2 * side + 2] = now[2 * side : 2 * side + 2]

        # anchor refinement: mean of genuine detections during the first period
        if not self.anchor_refined and ok[0] and ok[1] and not any(recon) and not any(fallback):
            self.acc += np.array(now)
            self.n_acc += 1
            if self.n_acc >= self.n_anchor_frames:
                self.vid_anchor = list(self.acc / self.n_acc)
                self.anchor_refined = True
                a = self.vid_anchor
                self.log(
                    f"  Video anchor refined (mean of {self.n_acc} frames): "
                    f"L=({a[0]:.1f},{a[1]:.1f}) R=({a[2]:.1f},{a[3]:.1f})"
                )

        self.ok_prev = ok[:]
        return (*self.last, ok[0], ok[1])

    def _at_edge(self, side: int, y: float, h: int) -> bool:
        """The centre is as high / low as the search can place it in the dot ROI."""
        tpl = self.tpl_l if side == 0 else self.tpl_r
        half = np.asarray(tpl).shape[0] // 2 if self.has_tpl[side] else 0
        return bool(y <= half + 0.5 or y >= h - 1 - half - 0.5)

    @property
    def angle_deg(self) -> float:
        """Tank angle of this frame relative to rest, in degrees; positive =
        counter-clockwise as seen in the image (the right side goes up). NaN when
        a dot was rebuilt or not found: the angle needs both dots."""
        return float(-np.degrees(self.phi)) if self.measured else float("nan")

    def health(self) -> tuple[float, float]:
        """Percentage of frames in which the left/right dot had to be reconstructed."""
        if self.n_frames == 0:
            return 0.0, 0.0
        return 100 * self.n_recon[0] / self.n_frames, 100 * self.n_recon[1] / self.n_frames

    def stats(self) -> dict:
        """Frame counts of the tracking (for the log)."""
        return {"frames": self.n_frames, "recon_l": self.n_recon[0], "recon_r": self.n_recon[1],
                "both_lost": self.n_both_lost, "blob_l": self.n_blob[0], "blob_r": self.n_blob[1],
                "held": self.n_held, "edge": self.n_edge, "rigid": self.n_rigid}
