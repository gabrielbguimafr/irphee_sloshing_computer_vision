"""Testes da máscara do líquido usada na visualização (não abre janela)."""

import numpy as np

from slosh.viewer import overlay_liquido


def test_overlay_pinta_do_perfil_ate_y_max():
    img = np.zeros((10, 4, 3), np.uint8)
    perfil = np.array([2.0, 5.4, np.nan, 9.6])
    out = overlay_liquido(img, perfil, y_max=8, cor=(200, 100, 0), alpha=0.5)
    pintado = out[..., 0] > 0
    # coluna 0: linhas 2..7 ; coluna 1: round(5.4)=5 -> 5..7
    assert pintado[:, 0].tolist() == [False, False] + [True] * 6 + [False, False]
    assert pintado[:, 1].tolist() == [False] * 5 + [True] * 3 + [False, False]
    # perfil NaN não pinta nada; perfil abaixo de y_max também não
    assert not pintado[:, 2].any()
    assert not pintado[:, 3].any()
    # mistura alpha: 0.5*200 + 0.5*0
    assert out[3, 0, 0] == 100 and out[3, 0, 1] == 50


def test_overlay_nao_altera_entrada():
    img = np.full((6, 3, 3), 40, np.uint8)
    overlay_liquido(img, np.zeros(3), y_max=6, cor=(255, 0, 0))
    assert (img == 40).all()
