"""Linha de comando.

``slosh run  config.toml [--freq 0960 ...] [--max-frames N] [--mostrar-frames]``
``slosh plot config.toml [--freq ...] [--dados PASTA] [--saida PASTA]``
"""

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
    r.add_argument("--sem-graficos", action="store_true", help="não gera as figuras .png")

    pl = sub.add_parser("plot", help="refaz os gráficos a partir dos .dat já salvos (sem vídeo)")
    pl.add_argument("config")
    pl.add_argument("--freq", nargs="*", help="só as figuras por vídeo destas frequências")
    pl.add_argument("--dados", help="pasta com os .dat (padrão: [caminhos].saida_dados); aceita saídas do MATLAB")
    pl.add_argument("--saida", help="pasta das figuras (padrão: [caminhos].saida_imagens)")
    pl.add_argument("--so-resposta", action="store_true", help="só as 4 curvas de resposta")

    g = sub.add_parser("gui", help="abre a interface gráfica (requer: pip install -e \".[gui]\")")
    g.add_argument("pasta", nargs="?", help="pasta de ensaio para abrir direto")

    a = ap.parse_args(argv)
    if a.cmd == "plot":
        return _cmd_plot(a)
    if a.cmd == "gui":
        try:
            from .gui.app import main as gui_main
        except ImportError:
            print('A interface precisa do PySide6. Instale com:  pip install -e ".[gui]"')
            return 1
        return gui_main(["slosh-gui"] + ([a.pasta] if a.pasta else []))
    if a.cmd == "run":
        cfg = load_config(a.config)
        if a.modo_leitura:
            cfg.seek = a.modo_leitura
        if a.mostrar_frames:
            cfg.mostrar_frames = True
        if a.passo_vis:
            cfg.passo_vis = max(1, a.passo_vis)
        if a.sem_graficos:
            cfg.salvar_graficos = False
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


def _cmd_plot(a) -> int:
    """``slosh plot``: as 10 figuras do V12 a partir dos .dat, sem processar vídeo."""
    from pathlib import Path

    from . import plots
    from .physics import natural_frequency

    cfg = load_config(a.config)
    dados = Path(a.dados) if a.dados else cfg.output_dat
    saida = Path(a.saida) if a.saida else cfg.output_img
    if not dados.is_dir():
        print(f"Pasta de dados não encontrada: {dados}")
        return 1
    f1_hz, _ = natural_frequency(cfg.w_tanque_mm, cfg.h_agua_mm)

    n = 0
    if not a.so_resposta:
        freqs = a.freq or [r.freq for r in cfg.runs]
        for f in freqs:
            if plots.figuras_video_de_arquivos(dados, saida, f, cfg.prefixo_figuras):
                n += 1
                print(f"  {f}: 6 figuras")
            else:
                print(f"  {f}: sem dados_movimento_cm_{f}.dat — pulando")
    ok = plots.figuras_resposta_de_arquivos(dados, saida, f1_hz)
    print("  curvas de resposta: " + ("4 figuras" if ok else "dados_fase.dat não encontrado — puladas"))
    print(f"\n=== {n} vídeo(s) + curvas de resposta. Figuras em: {saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
