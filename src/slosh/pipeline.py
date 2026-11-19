"""Processamento de um vídeo e de uma bateria de vídeos (BLOCOS 4 a 6 do V12)."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

import numpy as np

from .calibration import Calibration
from .config import Config, Run
from .dots import DotTracker, enhance_dot
from .matlab_compat import round_half_away, save_ascii
from .physics import (
    clean_crest_series,
    frame_metrics,
    natural_frequency,
    phase_fit,
    phase_segment_deviations,
    semi_amplitude_samples,
)
from .stats import erro_media, picos_por_ciclo
from .surface import SurfaceParams, detect_surface, postprocess_profile
from .video import VideoSource


def omega_adim(freq: str) -> float:
    """'0960' -> 0.960. Igual ao str2double do MATLAB: sufixos ('1000d') viram NaN."""
    try:
        return float(freq) / 1000
    except ValueError:
        return float("nan")


def omega_axis(freq: str) -> float:
    """Eixo Ω dos gráficos/arquivos agregados (remove sufixos, como o regexprep do V12)."""
    return float(re.sub(r"[^\d.]", "", freq)) / 1000


@dataclass
class VideoResult:
    freq: str
    fps: float
    n_frames: int
    frame_ini: int
    frame_fim: int
    tempo: np.ndarray
    cm_x: np.ndarray            # deslocamento_cm_corrigido (mm)
    cm_y: np.ndarray            # deslocamento_cm_y_corrigido (mm)
    tanque_mm: np.ndarray       # posicao_tanque_mm_zero
    amp_left: np.ndarray
    amp_right: np.ndarray
    crest_pct: np.ndarray
    trough_pct: np.ndarray
    eta: np.ndarray             # (N_x, n_frames_janela) em mm
    xi_mm: np.ndarray
    fase_graus: float = np.nan
    x_hat_pct: float = np.nan
    y_hat_pct: float = np.nan
    crista_mm: float = np.nan
    vale_mm: float = np.nan
    crista_pct: float = np.nan
    vale_pct: float = np.nan
    altura_mm: float = np.nan
    altura_pct: float = np.nan
    media_desl_cm: float = np.nan
    media_desl_cm_y: float = np.nan
    # barras de erro (mesma unidade da grandeza; ver Config.tipo_erro)
    erro_fase_graus: float = np.nan
    erro_x_hat_pct: float = np.nan
    erro_y_hat_pct: float = np.nan
    erro_crista_pct: float = np.nan
    erro_vale_pct: float = np.nan
    n_segmentos_fase: int = 0
    n_ciclos_crista: int = 0
    timings: dict = field(default_factory=dict)
    prev_anchor: tuple = ()


def analyze_video(
    cfg: Config,
    cal: Calibration,
    run: Run,
    prev_anchor=None,
    max_frames: int | None = None,
    log=print,
    viewer=None,
) -> VideoResult:
    """Processa um vídeo. ``viewer`` (opcional, ``slosh.viewer.FrameViewer``)
    mostra a detecção frame a frame, como o MOSTRAR_FRAMES do V12."""
    f1_hz, _ = natural_frequency(cfg.w_tanque_mm, cfg.h_agua_mm)
    roi = cfg.roi_for(run.freq)
    w = roi.w
    ymb = min(cfg.y_max_for(run.freq), roi.h)
    px = cal.px_to_mm
    h_est_px = cfg.h_agua_mm / px

    vs = VideoSource(run.video)
    fps, nF = vs.fps, vs.n_frames
    fi = max(1, round_half_away(run.t_inicio * fps))
    ff = min(nF, round_half_away(run.t_final * fps))
    if max_frames:
        ff = min(ff, fi + max_frames - 1)
    log(f"Vídeo {run.freq}: frames {fi}–{ff}  ({run.t_inicio:.1f}s–{run.t_final:.1f}s)")

    # grid fixo do perfil η no referencial do tanque
    largura = cal.offset_r - cal.offset_l
    N = round_half_away(largura) + 1
    frac = np.linspace(0, 1, N)
    xi_mm = np.linspace(0, cfg.w_tanque_mm, N)
    eta = np.full((N, ff - fi + 1), np.nan)

    nan = lambda: np.full(nF, np.nan)  # noqa: E731
    cm_x, cm_y, amp_l, amp_r = nan(), nan(), nan(), nan()
    pos_tanque, pos_global, crest, trough = nan(), nan(), nan(), nan()

    f_exc = omega_adim(run.freq) * f1_hz
    n_anchor = max(30, round_half_away(3 * fps / f_exc)) if f_exc > 0 else round_half_away(3 * fps)
    tracker = DotTracker(
        cal.tpl_l, cal.tpl_r, cal.rest,
        prev_anchor if prev_anchor is not None else cal.rest,
        n_anchor, log=log,
    )
    sp = SurfaceParams(mode=cfg.modo_filtro, janela_busca=cfg.janela_busca)
    x_dots0 = cfg.roi_dots.x0

    pos_ant = cal.centro_global
    perfil_ant = np.full(w, np.nan)
    first_shift = False
    t_read = t_dots = t_surf = t_post = t_vis = 0.0
    if viewer is not None:
        viewer.novo_video()
    t0 = time.perf_counter()
    tick = t0

    for k, frame in vs.frames(fi, ff, cfg.seek):
        now_ = time.perf_counter(); t_read += now_ - tick; tick = now_
        i = k - 1

        # --- PARTE 1: dots / posição do tanque ---
        roi_d = enhance_dot(cfg.roi_dots.crop(frame)[..., ::-1], cfg.usar_realce_dot, cfg.metodo_realce_dot)
        cxL, cyL, cxR, cyR, okL, okR = tracker.update(roi_d, run.freq)
        center = pos_ant
        if okL and okR:
            pg = (cxL + cxR) / 2 + x_dots0
            pos_global[i] = pg
            if not first_shift:
                center, first_shift = pg, True
            elif abs(pg - pos_ant) < 50:
                center = pg
        pos_ant = center
        pos_tanque[i] = center
        now_ = time.perf_counter(); t_dots += now_ - tick; tick = now_

        mid = min(w - 2, max(1, round_half_away(center - roi.x0)))
        col_l = max(0, mid + cal.offset_l + cfg.margem_parede_px)
        col_r = min(w - 1, mid + cal.offset_r - cfg.margem_parede_px)
        if col_r - col_l < 10:
            col_l = max(0, mid + cal.offset_l)
            col_r = min(w - 1, mid + cal.offset_r)

        # --- PARTE 2: superfície ---
        roi_rgb = roi.crop(frame)[:ymb, :, ::-1]
        perfil = detect_surface(roi_rgb, col_l, col_r, perfil_ant, cal.y_ref, ymb, sp)
        now_ = time.perf_counter(); t_surf += now_ - tick; tick = now_

        # --- PARTE 3: filtragem espacial ---
        perfil = postprocess_profile(perfil, perfil_ant if k > fi else None, col_l, col_r)
        perfil_ant = perfil

        # --- PARTE 4: CM, amplitudes, η ---
        m = frame_metrics(perfil, cal.y_ref, mid, col_l, col_r, h_est_px, px)
        cm_x[i], cm_y[i] = m.cm_x_mm, m.cm_y_mm
        amp_l[i], amp_r[i] = m.amp_left_mm, m.amp_right_mm
        crest[i], trough[i] = m.crest_px, m.trough_px

        eta_roi = cfg.h_agua_mm + (cal.y_ref - perfil) * px
        q = (center - roi.x0) + cal.offset_l + frac * largura
        eta[:, k - fi] = np.interp(q, np.arange(w), eta_roi, left=np.nan, right=np.nan)
        now_ = time.perf_counter(); t_post += now_ - tick; tick = now_

        # --- PARTE 5: visualização (opcional) ---
        if viewer is not None and viewer.ativo:
            dx = x_dots0 - roi.x0          # roi_dots -> ROI da superfície
            dy = cfg.roi_dots.y0 - roi.y0
            dots_xy = [(cx + dx, cy + dy) for cx, cy, ok in ((cxL, cyL, okL), (cxR, cyR, okR))
                       if ok and np.isfinite(cx)]
            cm_x_px = mid + m.cm_x_mm / px if np.isfinite(m.cm_x_mm) else np.nan
            cm_y_px = m.y_cm_row if np.isfinite(m.y_cm_row) else cal.y_ref
            viewer.mostrar(
                freq=run.freq, k=k, fps=fps, roi_rgb=roi.crop(frame)[..., ::-1], perfil=perfil,
                y_max=ymb, y_ref=cal.y_ref, mid=mid, col_l=col_l, col_r=col_r,
                parede_l=max(0, mid + cal.offset_l), parede_r=min(w - 1, mid + cal.offset_r),
                centro_cal=cal.centro_global - roi.x0, dots_xy=dots_xy,
                cm_xy=(cm_x_px, cm_y_px), cm_mm=(m.cm_x_mm, m.cm_y_mm),
            )
            now_ = time.perf_counter(); t_vis += now_ - tick; tick = now_

        if (k - fi) % 300 == 0:
            el = time.perf_counter() - t0
            log(f"    frame {k} ({k - fi + 1}/{ff - fi + 1}) — {(k - fi + 1) / el:.1f} frames/s")

    vs.close()
    n_proc = max(1, int(np.sum(~np.isnan(pos_tanque))))
    timings = {
        "total_s": time.perf_counter() - t0,
        "leitura_ms": 1e3 * t_read / n_proc,
        "dots_ms": 1e3 * t_dots / n_proc,
        "superficie_ms": 1e3 * t_surf / n_proc,
        "pos_proc_ms": 1e3 * t_post / n_proc,
        "vis_ms": 1e3 * t_vis / n_proc,
        "frames": n_proc,
    }

    fL, fR = tracker.health()
    log(f"  Reconstrução de dots: L={fL:.0f}% R={fR:.0f}% dos frames")
    if fL > 30 or fR > 30:
        log("  AVISO: um dot foi reconstruído em >30% dos frames — recalibre a ROI dos dots.")

    # --- BLOCO 4.5: remoção de DC ---
    win = slice(fi - 1, ff)
    tanque_mm = (pos_tanque - cal.centro_global) * px
    tanque_mm = tanque_mm - np.nanmean(tanque_mm)
    cm_xc = cm_x - np.nanmean(cm_x[win])
    cm_yc = cm_y - np.nanmean(cm_y[win])

    res = VideoResult(
        freq=run.freq, fps=fps, n_frames=nF, frame_ini=fi, frame_fim=ff,
        tempo=np.arange(1, nF + 1) / fps, cm_x=cm_xc, cm_y=cm_yc, tanque_mm=tanque_mm,
        amp_left=amp_l - np.nanmean(amp_l), amp_right=amp_r - np.nanmean(amp_r),
        crest_pct=np.empty(0), trough_pct=np.empty(0), eta=eta, xi_mm=xi_mm,
        timings=timings, prev_anchor=tuple(tracker.prev_anchor),
    )

    # --- BLOCO 4.6: fase (+ barra de erro por segmentos de 2 períodos) ---
    tipo = cfg.tipo_erro
    f_exc_hz = omega_adim(run.freq) * f1_hz
    omega = 2 * np.pi * f_exc_hz
    idx = np.arange(fi - 1, ff)
    idx = idx[~np.isnan(cm_xc[idx]) & ~np.isnan(tanque_mm[idx])]
    if idx.size > round_half_away(2 * fps) and np.isfinite(omega):
        t_loc = (idx - idx[0]) / fps
        d, pt, at, pc, ac = phase_fit(t_loc, tanque_mm[idx], cm_xc[idx], omega)
        res.fase_graus = float(d)
        dev = phase_segment_deviations(t_loc, tanque_mm[idx], cm_xc[idx], omega, f_exc_hz, fps, np.radians(d))
        res.erro_fase_graus = erro_media(dev, tipo, dev.size)
        res.n_segmentos_fase = int(dev.size)
        log(f"  Fase: tanque={pt:.1f}° (amp={at:.2f}mm) | CM={pc:.1f}° (amp={ac:.2f}mm) | "
            f"Δφ={d:.1f}° ± {res.erro_fase_graus:.1f}° ({tipo}, {dev.size} segmentos)")
    else:
        log("  Fase: insuficientes pontos válidos")

    # --- BLOCO 4.7 / 4.7-Y: amplitudes do CM (+ dispersão de picos e vales) ---
    xh, xs = semi_amplitude_samples(cm_xc[win])
    yh, ys = semi_amplitude_samples(cm_yc[win])
    res.x_hat_pct = xh / cfg.w_tanque_mm * 100
    res.y_hat_pct = yh / cfg.h_agua_mm * 100
    res.erro_x_hat_pct = erro_media(xs, tipo, xs.size) / cfg.w_tanque_mm * 100
    res.erro_y_hat_pct = erro_media(ys, tipo, ys.size) / cfg.h_agua_mm * 100
    log(f"  X_hat semi = {xh:.2f} mm -> X_hat = {res.x_hat_pct:.2f}% ± {res.erro_x_hat_pct:.2f}% | "
        f"Y_hat = {res.y_hat_pct:.2f}% ± {res.erro_y_hat_pct:.2f}%")

    # --- BLOCO 4.8: cristas e vales — média de UM PICO POR CICLO ---
    crest_mm = clean_crest_series(crest * px)
    trough_mm = clean_crest_series(trough * px)
    crista_mm, picos_c = picos_por_ciclo(crest_mm[win], fps, f_exc_hz)
    vale_prof_mm, picos_v = picos_por_ciclo(-trough_mm[win], fps, f_exc_hz)
    res.crista_mm = crista_mm
    res.vale_mm = -vale_prof_mm  # negativo (abaixo do repouso), convenção do V12
    res.altura_mm = res.crista_mm - res.vale_mm
    res.n_ciclos_crista = int(picos_c.size)
    res.erro_crista_pct = erro_media(picos_c, tipo, picos_c.size) / cfg.w_tanque_mm * 100
    res.erro_vale_pct = erro_media(picos_v, tipo, picos_v.size) / cfg.w_tanque_mm * 100
    res.media_desl_cm = float(np.nanmean(np.abs(cm_xc)))
    res.media_desl_cm_y = float(np.nanmean(np.abs(cm_yc)))
    res.crista_pct = res.crista_mm / cfg.w_tanque_mm * 100
    res.vale_pct = -res.vale_mm / cfg.w_tanque_mm * 100
    res.altura_pct = res.crista_pct + res.vale_pct
    res.crest_pct = crest_mm / cfg.w_tanque_mm * 100
    res.trough_pct = trough_mm / cfg.w_tanque_mm * 100
    log(f"  ζ_crista/w = {res.crista_pct:.2f}% ± {res.erro_crista_pct:.2f}% | "
        f"ζ_vale/w = {res.vale_pct:.2f}% ± {res.erro_vale_pct:.2f}% | ΔX CM médio = {res.media_desl_cm:.2f} mm")
    t = timings
    log(
        f"  Tempo: {t['total_s']:.1f} s para {t['frames']} frames — por frame: leitura {t['leitura_ms']:.1f} ms | "
        f"dots {t['dots_ms']:.1f} ms | superfície {t['superficie_ms']:.1f} ms | pós {t['pos_proc_ms']:.1f} ms"
        + (f" | visualização {t['vis_ms']:.1f} ms" if t["vis_ms"] > 0 else "")
    )
    return res


def save_video_result(cfg: Config, r: VideoResult) -> None:
    """Mesmos arquivos .dat do V12 (BLOCO 4.9) + um .npz com tudo."""
    out = cfg.output_dat
    out.mkdir(parents=True, exist_ok=True)
    t = r.tempo
    f = r.freq
    save_ascii(out / f"dados_movimento_cm_{f}.dat", np.column_stack([t, r.cm_x]))
    save_ascii(out / f"dados_movimento_cm_y_{f}.dat", np.column_stack([t, r.cm_y]))
    save_ascii(out / f"dados_movimento_tanque_{f}.dat", r.tanque_mm)
    save_ascii(out / f"dados_amp_lr_{f}.dat", np.column_stack([t, r.amp_left, r.amp_right]))
    save_ascii(out / f"dados_cristas_vales_{f}.dat", np.column_stack([t, r.crest_pct, r.trough_pct]))
    if cfg.salvar_eta:
        save_ascii(out / f"dados_eta_perfil_{f}.dat", r.eta)
    np.savez_compressed(
        out / f"resultado_{f}.npz",
        tempo=t, cm_x=r.cm_x, cm_y=r.cm_y, tanque_mm=r.tanque_mm,
        amp_left=r.amp_left, amp_right=r.amp_right, crest_pct=r.crest_pct, trough_pct=r.trough_pct,
        eta=r.eta.astype(np.float32), xi_mm=r.xi_mm, frame_ini=r.frame_ini, frame_fim=r.frame_fim,
        fase_graus=r.fase_graus, x_hat_pct=r.x_hat_pct, y_hat_pct=r.y_hat_pct,
        crista_pct=r.crista_pct, vale_pct=r.vale_pct,
        erro_fase_graus=r.erro_fase_graus, erro_x_hat_pct=r.erro_x_hat_pct,
        erro_y_hat_pct=r.erro_y_hat_pct, erro_crista_pct=r.erro_crista_pct, erro_vale_pct=r.erro_vale_pct,
        tipo_erro=cfg.tipo_erro,
    )


def save_summary(cfg: Config, results: list[VideoResult]) -> None:
    """Arquivos agregados por frequência (BLOCO 6).

    Como no V12, as colunas de ERRO ficam no fim: quem lê só as colunas 1–2
    (ou 1–4 em ``dados_superficie_percent``) continua funcionando.
    """
    out = cfg.output_dat
    om = np.array([omega_axis(r.freq) for r in results])
    col = lambda a: np.array([getattr(r, a) for r in results])  # noqa: E731
    save_ascii(out / "dados_cm_total_percent.dat", np.column_stack([om, col("x_hat_pct"), col("erro_x_hat_pct")]))
    save_ascii(out / "dados_cm_y_total_percent.dat", np.column_stack([om, col("y_hat_pct"), col("erro_y_hat_pct")]))
    save_ascii(out / "dados_media_deslocamento_cm.dat", np.column_stack([om, col("media_desl_cm")]))
    save_ascii(out / "dados_media_deslocamento_cm_y.dat", np.column_stack([om, col("media_desl_cm_y")]))
    save_ascii(out / "dados_media_maior_menor.dat", np.column_stack([om, col("crista_mm"), col("vale_mm")]))
    save_ascii(out / "dados_media_altura.dat", np.column_stack([om, col("altura_mm"), col("altura_pct")]))
    save_ascii(out / "dados_superficie_percent.dat",
               np.column_stack([om, col("crista_pct"), col("vale_pct"), col("altura_pct"),
                                col("erro_crista_pct"), col("erro_vale_pct")]))
    save_ascii(out / "dados_fase.dat", np.column_stack([om, col("fase_graus"), col("erro_fase_graus")]))


def run_batch(cfg: Config, cal: Calibration, freqs=None, max_frames=None, log=print,
              viewer=None) -> list[VideoResult]:
    """Processa a bateria em sequência, herdando a âncora dos dots entre vídeos (como o V12)."""
    results = []
    anchor = None
    for run in cfg.runs:
        if freqs and run.freq not in freqs:
            continue
        r = analyze_video(cfg, cal, run, anchor, max_frames=max_frames, log=log, viewer=viewer)
        anchor = r.prev_anchor
        save_video_result(cfg, r)
        results.append(r)
        save_summary(cfg, results)  # incremental, como no V12
        if cfg.salvar_graficos:
            save_figures(cfg, r, results, log)
    return results


def save_figures(cfg: Config, r: VideoResult, results: list[VideoResult], log=print) -> None:
    """Gráficos do BLOCO 4.9 do V12: 6 figuras do vídeo + as 4 curvas de
    resposta com todas as frequências processadas até agora (incremental).
    Como no V12, uma falha de gráfico só gera aviso e o processamento segue."""
    from . import plots  # Matplotlib só é carregado se houver gráficos

    try:
        plots.figuras_video(
            cfg.output_img, r.freq, r.tempo, r.cm_x, r.cm_y, r.tanque_mm,
            r.amp_left, r.amp_right, r.crest_pct, r.trough_pct, prefixo=cfg.prefixo_figuras,
        )
        f1_hz, _ = natural_frequency(cfg.w_tanque_mm, cfg.h_agua_mm)
        col = lambda a: np.array([getattr(x, a) for x in results])  # noqa: E731
        plots.figuras_resposta(
            cfg.output_img, f1_hz, np.array([omega_axis(x.freq) for x in results]),
            crista_pct=col("crista_pct"), vale_pct=col("vale_pct"), fase_graus=col("fase_graus"),
            x_hat_pct=col("x_hat_pct"), y_hat_pct=col("y_hat_pct"),
            erro_crista=col("erro_crista_pct"), erro_vale=col("erro_vale_pct"),
            erro_fase=col("erro_fase_graus"), erro_x=col("erro_x_hat_pct"), erro_y=col("erro_y_hat_pct"),
        )
        log(f"  Gráficos salvos em: {cfg.output_img}")
    except Exception as e:  # noqa: BLE001 — gráfico nunca derruba o processamento
        log(f"  AVISO: gráficos falharam ({e}) — continuando.")
