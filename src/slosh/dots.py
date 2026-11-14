"""Rastreamento dos dots do tanque (port de detectar_dots_template.m, realce_dot.m
e da PARTE 1 do loop do V12).

``normxcorr2`` do MATLAB é substituído por ``cv2.matchTemplate`` com
``TM_CCOEFF_NORMED`` — mesma fórmula (correlação cruzada normalizada), só que
calculada apenas nas posições de sobreposição total ('valid'). É bem mais
rápido e evita os picos espúrios de borda da saída 'full'.

Coordenadas 0-based dentro da ROI dos dots.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from .matlab_compat import round_half_away


# ---------------------------------------------------------------------------
# Realce (realce_dot.m)
# ---------------------------------------------------------------------------
def enhance_dot(rgb: np.ndarray, use: bool = False, method: str = "tophat") -> np.ndarray:
    """Imagem 2D usada no template matching. ``rgb`` em ordem RGB.

    ``use=False`` -> canal vermelho (comportamento legado do V12).
    Obs.: ``strel('disk',12)`` do MATLAB é uma aproximação por linhas; aqui
    usamos o disco elíptico exato do OpenCV. Recalibre ao trocar o realce.
    """
    if not use:
        return rgb[..., 0]
    base = np.maximum(rgb[..., 0], rgb[..., 2])
    if method == "canal":
        return base
    se = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (25, 25))
    fundo = cv2.morphologyEx(base, cv2.MORPH_CLOSE, se)
    return 255 - (fundo - base)


# ---------------------------------------------------------------------------
# Template matching de um dot
# ---------------------------------------------------------------------------
def _parabolic(cm, c0, cp):
    den = cm - 2 * c0 + cp
    if abs(den) > 1e-10:
        d = (cm - cp) / (2 * den)
        if abs(d) < 1:
            return d
    return 0.0


def match_template_local(img, tpl, last_cx, last_cy, sr_x, sr_y, score_min):
    """Retorna (cx, cy, score, ok) — centro sub-pixel do dot em ``img``."""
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
    """Port de detectar_dots_template.m. ``last`` = (cxL, cyL, cxR, cyR)."""
    hw = roi.shape[1] // 2
    cxL, cyL, cxR, cyR = last
    xl, yl, sl, okl = match_template_local(roi[:, :hw], tpl_l, cxL, cyL, sr_x, sr_y, score_min)
    lcx_r = cxR - hw if not np.isnan(cxR) else np.nan
    xr, yr, sr_, okr = match_template_local(roi[:, hw:], tpl_r, lcx_r, cyR, sr_x, sr_y, score_min)
    if okr:
        xr += hw
    return (xl, yl, okl, sl), (xr, yr, okr, sr_)


# ---------------------------------------------------------------------------
# Rastreador com estado (PARTE 1 do loop de frames do V12)
# ---------------------------------------------------------------------------
@dataclass
class TrackerParams:
    search_radius_x: int = 25
    search_radius_y: int = 20
    score_min: float = 0.6
    max_dot_jump: float = 20.0  # vs. repouso do vídeo
    max_dot_step: float = 10.0  # entre frames consecutivos
    acq_radius_x: int = 70
    acq_radius_y: int = 45
    acq_score_min: float = 0.45
    acq_max_dx: float = 150.0
    acq_max_dy: float = 80.0


@dataclass
class DotTracker:
    """Máquina de estados do tracking dos dots, idêntica ao V12.

    rest_*: posição de repouso da calibração (ref_*_rest, 0-based).
    prev_anchor: âncora herdada do vídeo anterior (busca-alvo da aquisição).
    """

    tpl_l: np.ndarray | None
    tpl_r: np.ndarray | None
    rest: tuple[float, float, float, float]  # cxL, cyL, cxR, cyR
    prev_anchor: tuple[float, float, float, float]
    n_anchor_frames: int
    p: TrackerParams = field(default_factory=TrackerParams)
    log: callable = print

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
        self.n_frames = 0
        self.n_recon = [0, 0]
        if (self.tpl_l is None or self.tpl_l.size == 0) or (self.tpl_r is None or self.tpl_r.size == 0):
            # TODO(port): detectar_dots.m (método morfológico) para o lado sem template
            raise NotImplementedError(
                "Template de dot ausente na calibração. O método morfológico "
                "(detectar_dots.m) ainda não foi portado — recalibre no MATLAB."
            )

    # -- aquisição no 1º frame do vídeo -----------------------------------
    def _acquire(self, roi, label=""):
        p = self.p
        (xl, yl, okl, sl), (xr, yr, okr, sr) = detect_dots_template(
            roi, self.tpl_l, self.tpl_r, tuple(self.prev_anchor),
            p.acq_radius_x, p.acq_radius_y, p.acq_score_min,
        )
        modo = "alvo"
        if not okl or not okr:
            (wxl, wyl, wokl, wsl), (wxr, wyr, wokr, wsr) = detect_dots_template(
                roi, self.tpl_l, self.tpl_r, (np.nan,) * 4, score_min=p.acq_score_min,
            )
            if not okl and wokl:
                xl, yl, okl, sl = wxl, wyl, wokl, wsl
            if not okr and wokr:
                xr, yr, okr, sr = wxr, wyr, wokr, wsr
            modo = "amplo"
        rcxL, rcyL, rcxR, rcyR = self.rest
        if okl and abs(xl - rcxL) < p.acq_max_dx and abs(yl - rcyL) < p.acq_max_dy:
            self.vid_anchor[0:2] = [xl, yl]
            self.prev_anchor = (xl, yl, self.prev_anchor[2], self.prev_anchor[3])
        if okr and abs(xr - rcxR) < p.acq_max_dx and abs(yr - rcyR) < p.acq_max_dy:
            self.vid_anchor[2:4] = [xr, yr]
            self.prev_anchor = (self.prev_anchor[0], self.prev_anchor[1], xr, yr)
        a = self.vid_anchor
        self.log(
            f"  Aquisição dots [{label}|{modo}]: L NCC={sl:.3f}@({a[0]:.0f},{a[1]:.0f}) ok={int(okl)} | "
            f"R NCC={sr:.3f}@({a[2]:.0f},{a[3]:.0f}) ok={int(okr)}"
        )
        self.reacquired = True

    # -- um frame ----------------------------------------------------------
    def update(self, roi, label="") -> tuple[float, float, float, float, bool, bool]:
        """Processa um frame. Retorna (cxL, cyL, cxR, cyR, okL, okR) após gates/reconstrução."""
        p = self.p
        if not self.reacquired:
            self._acquire(roi, label)

        anc = []
        for side in (0, 1):
            i = 2 * side
            if self.ok_prev[side] and not np.isnan(self.last[i]):
                anc += self.last[i : i + 2]
            elif not np.isnan(self.vid_anchor[i]):
                anc += self.vid_anchor[i : i + 2]
            else:
                anc += self.last[i : i + 2]

        (xl, yl, okl, _), (xr, yr, okr, _) = detect_dots_template(
            roi, self.tpl_l, self.tpl_r, tuple(anc), p.search_radius_x, p.search_radius_y, p.score_min
        )
        now = [xl, yl, xr, yr]
        ok = [okl, okr]

        for side in (0, 1):
            i = 2 * side
            # gate de PASSO (só rastreando)
            if self.ok_prev[side] and ok[side] and not np.isnan(self.last[i]) and abs(now[i] - self.last[i]) > p.max_dot_step:
                ok[side] = False
            # gate de SALTO vs repouso do vídeo
            if ok[side] and not np.isnan(self.vid_anchor[i]) and abs(now[i] - self.vid_anchor[i]) > p.max_dot_jump:
                ok[side] = False

        recon = [False, False]
        if ok[0] and not ok[1] and not np.isnan(self.dist_x):
            now[2], now[3] = now[0] + self.dist_x, now[1] + self.dist_y
            ok[1] = recon[1] = True
        elif ok[1] and not ok[0] and not np.isnan(self.dist_x):
            now[0], now[1] = now[2] - self.dist_x, now[3] - self.dist_y
            ok[0] = recon[0] = True

        self.n_frames += 1
        self.n_recon[0] += recon[0]
        self.n_recon[1] += recon[1]

        for side in (0, 1):
            if ok[side]:
                self.last[2 * side : 2 * side + 2] = now[2 * side : 2 * side + 2]

        # refino da âncora: média das detecções genuínas no 1º período
        if not self.anchor_refined and ok[0] and ok[1] and not any(recon):
            self.acc += np.array(now)
            self.n_acc += 1
            if self.n_acc >= self.n_anchor_frames:
                self.vid_anchor = list(self.acc / self.n_acc)
                self.anchor_refined = True
                a = self.vid_anchor
                self.log(
                    f"  Âncora do vídeo refinada (média de {self.n_acc} frames): "
                    f"L=({a[0]:.1f},{a[1]:.1f}) R=({a[2]:.1f},{a[3]:.1f})"
                )

        self.ok_prev = ok[:]
        return (*self.last, ok[0], ok[1])

    def health(self) -> tuple[float, float]:
        if self.n_frames == 0:
            return 0.0, 0.0
        return 100 * self.n_recon[0] / self.n_frames, 100 * self.n_recon[1] / self.n_frames
