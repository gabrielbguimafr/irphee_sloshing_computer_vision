"""Gráficos: geração dos 10 .png do V12 com dados sintéticos (sem vídeo, sem janela)."""

import numpy as np

from slosh import plots

FIGS_VIDEO = [
    "amp_064_freq_0960_picos.png",
    "amp_064_freq_0960_maior_menor.png",
    "movimento_cm_064_0960.png",
    "movimento_cm_y_064_0960.png",
    "movimento_tanque_064_0960.png",
    "fase_ciclo_064_0960.png",
]
FIGS_RESPOSTA = [
    "amplitude_superficie_omega.png",
    "diagrama_fase_bode.png",
    "amplitude_cm_omega.png",
    "amplitude_cm_y_omega.png",
]


def _series(n=600, fps=30.0):
    t = np.arange(1, n + 1) / fps
    s = np.sin(2 * np.pi * 1.2 * t)
    nan = np.full(n, np.nan)
    janela = slice(100, 500)  # fora da janela as séries são NaN, como no V12

    def jan(v):
        out = nan.copy()
        out[janela] = v[janela]
        return out

    return t, jan(20 * s), jan(2 * s**2), jan(3 * np.cos(2 * np.pi * 1.2 * t)), jan(30 * s), jan(-25 * s), jan(
        20 + 10 * s), jan(-10 - 5 * s)


def test_figuras_video_gera_os_6_png(tmp_path):
    t, cmx, cmy, tq, al, ar, cr, tr = _series()
    plots.figuras_video(tmp_path, "0960", t, cmx, cmy, tq, al, ar, cr, tr)
    for nome in FIGS_VIDEO:
        assert (tmp_path / nome).stat().st_size > 0, nome


def test_figuras_resposta_com_e_sem_erro(tmp_path):
    om = np.array([0.98, 0.90, 0.95, 1.00])  # fora de ordem de propósito
    v = np.array([3.0, 1.0, 2.0, 2.5])
    erro = np.array([0.1, np.nan, 0.2, 0.1])  # NaN = ponto sem barra
    plots.figuras_resposta(tmp_path / "com", 1.24, om, v, v / 2, -90 * v / 3, v, v / 5,
                           erro, erro, erro, erro, erro)
    plots.figuras_resposta(tmp_path / "sem", 1.24, om, v, v / 2, -90 * v / 3, v, None)
    for nome in FIGS_RESPOSTA:
        assert (tmp_path / "com" / nome).exists()
    # sem Ŷ, a F10-Y não é gerada
    assert not (tmp_path / "sem" / "amplitude_cm_y_omega.png").exists()
    assert (tmp_path / "sem" / "amplitude_cm_omega.png").exists()


def _salvar(path, A):
    np.savetxt(path, np.atleast_2d(A))


def test_refaz_de_arquivos_formato_matlab_antigo_e_novo(tmp_path):
    dados = tmp_path / "dados"
    dados.mkdir()
    om = np.array([0.90, 0.95, 1.00])
    # formato antigo (2 / 4 colunas, sem erro) — como os .dat de junho do MATLAB
    _salvar(dados / "dados_fase.dat", np.column_stack([om, [-5, -90, -170]]))
    _salvar(dados / "dados_cm_total_percent.dat", np.column_stack([om, [1, 5, 2]]))
    _salvar(dados / "dados_superficie_percent.dat", np.column_stack([om, [3, 20, 8], [2, 10, 5], [5, 30, 13]]))
    t, cmx, cmy, tq, al, ar, cr, tr = _series()
    _salvar(dados / "dados_movimento_cm_0960.dat", np.column_stack([t, cmx]))
    _salvar(dados / "dados_movimento_tanque_0960.dat", tq[:, None])
    _salvar(dados / "dados_cristas_vales_0960.dat", np.column_stack([t, cr, tr]))
    # sem amp_lr e sem cm_y: as figuras saem vazias, sem erro

    figs = tmp_path / "figs"
    assert plots.figuras_video_de_arquivos(dados, figs, "0960")
    assert not plots.figuras_video_de_arquivos(dados, figs, "0970")
    assert plots.figuras_resposta_de_arquivos(dados, figs, 1.24)
    for nome in FIGS_VIDEO + FIGS_RESPOSTA[:3]:
        assert (figs / nome).exists(), nome

    # formato novo (com colunas de erro)
    _salvar(dados / "dados_fase.dat", np.column_stack([om, [-5, -90, -170], [0.1, 2, 0.5]]))
    assert plots.figuras_resposta_de_arquivos(dados, tmp_path / "figs2", 1.24)
