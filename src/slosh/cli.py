"""Linha de comando: ``slosh run config.toml [--freq 0960 ...] [--max-frames N]``."""

from __future__ import annotations

import argparse
import sys

from .calibration import check_compatible, load_matlab_calibration
from .config import load_config
from .pipeline import run_batch


def main(argv=None) -> int:
    # O console do Windows (cp1252) quebra nos símbolos dos logs (Δφ, ζ, ±).
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap =argparse.ArgumentParser(prog="slosh", description="Análise de sloshing por visão computacional")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="processa os vídeos de um arquivo de configuração")
    r.add_argument("config")
    r.add_argument("--freq", nargs="*", help="processa só estas frequências (ex.: 0960 0970)")
    r.add_argument("--max-frames", type=int, default=None, help="limita os frames por vídeo (teste rápido)")
    r.add_argument("--modo-leitura", choices=["seek", "sequencial"], help="sobrescreve [leitura].modo")
    r.add_argument("--mostrar-frames", action="store_true",
                   help="abre uma janela com a detecção frame a frame (como o MOSTRAR_FRAMES do MATLAB)")
    r.add_argument("--passo-vis", type=int, default=None,
                   help="na visualização, desenha 1 a cada N frames (todos continuam sendo processados)")

    a = ap.parse_args(argv)
    if a.cmd == "run":
        cfg = load_config(a.config)
        if a.modo_leitura:
            cfg.seek = a.modo_leitura
        if a.mostrar_frames:
            cfg.mostrar_frames = True
        if a.passo_vis:
            cfg.passo_vis = max(1, a.passo_vis)
        cal = load_matlab_calibration(cfg.calib_decaimento, cfg.offsets_paredes)
        r0 = cfg.roi_dots
        check_compatible(cal, (r0.y0 + 1, r0.y1, r0.x0 + 1, r0.x1), cfg.usar_realce_dot)
        print(f"Calibração: y_ref={cal.y_ref + 1:.0f} px (1-based) | centro={cal.centro_global + 1:.1f} px | "
              f"px_to_mm={cal.px_to_mm:.6f}")
        viewer = None
        if cfg.mostrar_frames:
            from .viewer import FrameViewer  # Matplotlib só é importado se a janela for usada
            viewer = FrameViewer(cfg.modo_filtro, passo=cfg.passo_vis)
        try:
            run_batch(cfg, cal, freqs=a.freq, max_frames=a.max_frames, viewer=viewer)
        finally:
            if viewer is not None:
                viewer.fechar()
        print(f"\n=== Processamento completo. Dados em: {cfg.output_dat}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
