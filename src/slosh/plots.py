"""Gráficos do V12 (as funções ``plot_*.m``), com Matplotlib.

Cada função reproduz a figura MATLAB de mesmo nome (cores, rótulos, limites e
nome do arquivo .png) e pode ser chamada sozinha, com quaisquer arrays — por
exemplo, a partir dos ``.dat``/``.npz`` já salvos, sem reprocessar vídeo.

Por vídeo (uma frequência):
    plot_amp_lr          F2     amplitude esquerda/direita × tempo
    plot_cristas_vales   F3     cristas e vales ζ/w (%) × tempo
    plot_cm              F5     CM horizontal × tempo
    plot_cm_y            F5-Y   CM vertical × tempo
    plot_tanque          F_tq   posição do tanque × tempo
    plot_histerese       F8     CM × posição do tanque

Curvas de resposta (todas as frequências), com barras de erro opcionais:
    plot_curva_resposta  F4     cristas e vales ζ/w (%) × Ω
    plot_diagrama_fase   F9     defasagem CM–tanque × Ω
    plot_curva_cm        F10    X̂ (%) × Ω
    plot_curva_cm_y      F10-Y  Ŷ (%) × Ω

As figuras são criadas com ``matplotlib.figure.Figure`` (sem ``pyplot``):
nenhuma janela abre, não há acúmulo de figuras em memória e não há conflito
com a janela de visualização frame a frame.
"""

from __future__ import annotations

import functools
from pathlib import Path

import matplotlib as mpl
import numpy as np
from matplotlib.figure import Figure
from matplotlib.ticker import MultipleLocator

# Mesmo tamanho do PNG do saveas do MATLAB (figura 560×420 px a 150 dpi = 875×656 px)
FIGSIZE = (560 / 96, 420 / 96)
DPI = 150

# Cores de uma letra do MATLAB
B, R, G, M, K = (0, 0, 1), (1, 0, 0), (0, 1, 0), (1, 0, 1), (0, 0, 0)

# Aparência padrão dos eixos do MATLAB
ESTILO_MATLAB = {
    # Arial (≈ Helvetica do MATLAB) e DejaVu Sans como reserva para ζ, Ω, ₁, X̂.
    # Não listar fontes ausentes: o Matplotlib avisa a cada texto.
    "font.family": ["Arial", "DejaVu Sans"],
    "font.size": 10,
    "axes.titlesize": 11,
    "axes.titleweight": "bold",
    "axes.labelsize": 11,
    "axes.linewidth": 0.5,
    "axes.edgecolor": (0.15, 0.15, 0.15),
    "axes.autolimit_mode": "round_numbers",  # limites alinhados aos ticks (ex.: 50–80, −20–40)
    "axes.xmargin": 0,
    "axes.ymargin": 0,
    "axes.unicode_minus": False,
    "grid.color": (0.15, 0.15, 0.15),
    "grid.alpha": 0.15,
    "grid.linewidth": 0.5,
    "xtick.direction": "in",
    "ytick.direction": "in",
    "xtick.top": True,       # box on: ticks espelhados
    "ytick.right": True,
    "xtick.color": (0.15, 0.15, 0.15),
    "ytick.color": (0.15, 0.15, 0.15),
    "legend.loc": "upper right",   # 'northeast', padrão do MATLAB
    "legend.fancybox": False,
    "legend.edgecolor": (0.15, 0.15, 0.15),
    "legend.framealpha": 1.0,
    "lines.linewidth": 0.5,
}


def _estilo_matlab(func):
    """Cria E salva a figura dentro do estilo (alguns parâmetros só valem no desenho)."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        with mpl.rc_context(ESTILO_MATLAB):
            return func(*args, **kwargs)

    return wrapper


# =========================================================================
# utilitários
# =========================================================================
def _num_matlab(v, _pos=None) -> str:
    """Rótulo de tick como o MATLAB: sem zeros à direita (0.9, 1, −20)."""
    s = f"{v:.6g}"
    return "0" if s in ("-0", "-0.0") else s


def _fig(nrows: int = 1):
    from matplotlib.ticker import FuncFormatter

    fig = Figure(figsize=FIGSIZE, dpi=DPI)
    axes = [fig.add_subplot(nrows, 1, i + 1) for i in range(nrows)]
    for ax in axes:
        ax.xaxis.set_major_formatter(FuncFormatter(_num_matlab))
        ax.yaxis.set_major_formatter(FuncFormatter(_num_matlab))
    return fig, axes


def _salvar(fig: Figure, pasta, nome: str) -> Path | None:
    if pasta is None:
        return None
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / nome
    fig.tight_layout()
    fig.savefig(caminho)
    return caminho


def _eixo_tempo(ax):
    """xticks de 10 em 10 s, como ``xticks(0:10:max(tempo))`` no MATLAB."""
    ax.xaxis.set_major_locator(MultipleLocator(10))
    ax.set_xlabel("Tempo (s)")


def _arr(x):
    return None if x is None else np.asarray(x, dtype=float).ravel()


def _com_erro(ax, x, y, erro, fmt, cor, **kw):
    """errorbar se houver erro, senão plot — como os plot_curva_*.m."""
    if erro is not None and np.any(np.isfinite(erro)):
        e = np.where(np.isfinite(erro), erro, 0.0)  # NaN = sem barra
        return ax.errorbar(x, y, yerr=e, fmt=fmt, color=cor, capsize=3, elinewidth=1.2, **kw)
    return ax.plot(x, y, fmt, color=cor, **kw)


# =========================================================================
# por vídeo
# =========================================================================
@_estilo_matlab
def plot_amp_lr(tempo, amp_left, amp_right, pasta=None, freq="", prefixo="064") -> Figure:
    """F2 — amplitude esquerda/direita vs tempo (``amp_<prefixo>_freq_<f>_picos.png``)."""
    fig, (a1, a2) = _fig(2)
    a1.plot(tempo, amp_left, color=B)
    a1.set_ylabel("Amplitude (mm)"); a1.set_title("Amplitude Esquerda"); a1.grid(True)
    _eixo_tempo(a1)
    a2.plot(tempo, amp_right, color=R)
    a2.set_ylabel("Amplitude (mm)"); a2.set_title("Amplitude Direita"); a2.grid(True)
    _eixo_tempo(a2)
    _salvar(fig, pasta, f"amp_{prefixo}_freq_{freq}_picos.png")
    return fig


@_estilo_matlab
def plot_cristas_vales(tempo, cristas_pct, vales_pct, pasta=None, freq="", prefixo="064") -> Figure:
    """F3 — cristas e vales ζ/w (%) vs tempo (``amp_<prefixo>_freq_<f>_maior_menor.png``)."""
    fig, (ax,) = _fig()
    ax.plot(tempo, cristas_pct, color=R, lw=1.2, label="Cristas")
    ax.plot(tempo, vales_pct, color=B, lw=1.2, label="Vales")
    ax.axhline(0, color=K, ls="--", lw=0.8)
    _eixo_tempo(ax)
    ax.set_ylabel("ζ/w (%)")
    ax.set_title(f"ζ/w — Cristas e Vales | Freq: {freq}")
    ax.legend(); ax.grid(True)
    _salvar(fig, pasta, f"amp_{prefixo}_freq_{freq}_maior_menor.png")
    return fig


@_estilo_matlab
def plot_cm(tempo, cm_x, pasta=None, freq="", prefixo="064") -> Figure:
    """F5 — CM horizontal, DC removido (``movimento_cm_<prefixo>_<f>.png``)."""
    fig, (ax,) = _fig()
    ax.plot(tempo, cm_x, color=B, lw=1)
    _eixo_tempo(ax)
    ax.set_ylabel("Deslocamento CM (mm)")
    ax.set_title(f"Oscilação do CM (DC removido) | Freq: {freq}")
    ax.grid(True)
    _salvar(fig, pasta, f"movimento_cm_{prefixo}_{freq}.png")
    return fig


@_estilo_matlab
def plot_cm_y(tempo, cm_y, pasta=None, freq="", prefixo="064") -> Figure:
    """F5-Y — CM vertical, DC removido; + = acima do repouso (``movimento_cm_y_<prefixo>_<f>.png``)."""
    fig, (ax,) = _fig()
    ax.plot(tempo, cm_y, color=M, lw=1)
    _eixo_tempo(ax)
    ax.set_ylabel("Deslocamento CM vertical (mm)")
    ax.set_title(f"Oscilação do CM vertical (Y, DC removido) | Freq: {freq}")
    ax.grid(True)
    _salvar(fig, pasta, f"movimento_cm_y_{prefixo}_{freq}.png")
    return fig


@_estilo_matlab
def plot_tanque(tempo, tanque_mm, pasta=None, freq="", prefixo="064") -> Figure:
    """F_tanque — movimento do tanque (``movimento_tanque_<prefixo>_<f>.png``)."""
    fig, (ax,) = _fig()
    ax.plot(tempo, tanque_mm, color=K, lw=1.5)
    _eixo_tempo(ax)
    ax.set_ylabel("Deslocamento (mm)")
    ax.set_title("Movimento do Tanque (Excitação)")
    ax.grid(True)
    _salvar(fig, pasta, f"movimento_tanque_{prefixo}_{freq}.png")
    return fig


@_estilo_matlab
def plot_histerese(tanque_mm, cm_x, pasta=None, freq="", prefixo="064") -> Figure:
    """F8 — ciclo CM × tanque, eixos na mesma escala (``fase_ciclo_<prefixo>_<f>.png``)."""
    fig, (ax,) = _fig()
    ax.plot(tanque_mm, cm_x, color=B, lw=1.5)
    ax.set_xlabel("Posição do Tanque (mm)")
    ax.set_ylabel("Posição do CM (mm)")
    ax.set_title(f"Ciclo de Histerese — Freq: {freq}")
    ax.grid(True)
    ax.set_aspect("equal", adjustable="datalim")  # axis equal
    _salvar(fig, pasta, f"fase_ciclo_{prefixo}_{freq}.png")
    return fig


# =========================================================================
# curvas de resposta (eixo x = Ω)
# =========================================================================
@_estilo_matlab
def plot_curva_resposta(omega, crista_pct, vale_pct, f1_hz, pasta=None,
                        erro_crista=None, erro_vale=None) -> Figure:
    """F4 — cristas e vales ζ/w (%) × Ω (``amplitude_superficie_omega.png``)."""
    om, cr, va = _arr(omega), _arr(crista_pct), _arr(vale_pct)
    ec, ev = _arr(erro_crista), _arr(erro_vale)
    fig, (ax,) = _fig()
    _com_erro(ax, om, cr, ec, "-^", G, lw=1.5, mfc=G, ms=6, label="Cristas")
    _com_erro(ax, om, va, ev, "-v", M, lw=1.5, mfc=M, ms=6, label="Vales")
    ax.set_xlabel("Frequência adimensional  Ω = f / f₁")
    ax.set_ylabel("Amplitude  ζ/w  (%)")
    ax.set_title(f"Curva de Resposta da Superfície Livre  [f₁ = {f1_hz:.3f} Hz]")
    ax.legend(loc="upper left"); ax.grid(True)
    if np.any(np.isfinite(om)):
        ax.set_xlim(np.nanmin(om) * 0.98, np.nanmax(om) * 1.02)
    # topo inclui a barra de erro (NaN no erro conta como 0), como no MATLAB
    sup = [cr + (np.nan_to_num(ec) if ec is not None else 0),
           va + (np.nan_to_num(ev) if ev is not None else 0)]
    topo = np.nanmax(np.concatenate(sup)) if np.any(np.isfinite(np.concatenate(sup))) else 1.0
    ax.set_ylim(0, topo * 1.15 + 1)
    _salvar(fig, pasta, "amplitude_superficie_omega.png")
    return fig


@_estilo_matlab
def plot_diagrama_fase(omega, fase_graus, pasta=None, erro_fase=None) -> Figure:
    """F9 — defasagem CM–tanque × Ω (``diagrama_fase_bode.png``).

    Esperado: ≈0° para Ω≪1, −90° na ressonância, ≈−180° para Ω≫1.
    """
    om, fa, ef = _arr(omega), _arr(fase_graus), _arr(erro_fase)
    fig, (ax,) = _fig()
    _com_erro(ax, om, fa, ef, "-o", R, lw=1.5, mfc=R, ms=4)
    for y, txt in ((0, "0°"), (-90, "−90°"), (-180, "−180°")):
        ax.axhline(y, color=K, ls="--", lw=0.5)
        ax.annotate(txt, (0.01, y), xycoords=("axes fraction", "data"),
                    xytext=(0, 2), textcoords="offset points", va="bottom", fontsize=9)
    ax.set_xlabel("Frequência adimensional  Ω = f / f₁")
    ax.set_ylabel("Defasagem (graus)")
    ax.set_title("Diagrama de Fase: Atraso do CM em relação ao Tanque")
    ax.grid(True); ax.set_ylim(-200, 20)
    ax.yaxis.set_major_locator(MultipleLocator(20))  # ticks −200, −180, …, 20 como no MATLAB
    _salvar(fig, pasta, "diagrama_fase_bode.png")
    return fig


@_estilo_matlab
def plot_curva_cm(omega, x_hat_pct, f1_hz, pasta=None, erro=None) -> Figure:
    """F10 — X̂ (%) = semi-amplitude do CM / largura (``amplitude_cm_omega.png``)."""
    fig, (ax,) = _fig()
    _com_erro(ax, _arr(omega), _arr(x_hat_pct), _arr(erro), "o", B, lw=1.5, mfc=B, ms=6)
    ax.set_xlabel("Frequência adimensional  Ω = f / f₁")
    ax.set_ylabel(r"Amplitude  $\hat{X}$  (%)")
    ax.set_title(f"Oscilação do CM — X̂ (%)  [f₁ = {f1_hz:.3f} Hz]")
    ax.grid(True)
    _salvar(fig, pasta, "amplitude_cm_omega.png")
    return fig


@_estilo_matlab
def plot_curva_cm_y(omega, y_hat_pct, f1_hz, pasta=None, erro=None) -> Figure:
    """F10-Y — Ŷ (%) = semi-amplitude do CM vertical / altura d'água (``amplitude_cm_y_omega.png``)."""
    fig, (ax,) = _fig()
    _com_erro(ax, _arr(omega), _arr(y_hat_pct), _arr(erro), "o", M, lw=1.5, mfc=M, ms=6)
    ax.set_xlabel("Frequência adimensional  Ω = f / f₁")
    ax.set_ylabel(r"Amplitude  $\hat{Y}$  (%)")
    ax.set_title(f"Oscilação do CM vertical — Ŷ (%)  [f₁ = {f1_hz:.3f} Hz]")
    ax.grid(True)
    _salvar(fig, pasta, "amplitude_cm_y_omega.png")
    return fig


# =========================================================================
# conjuntos (usados pelo pipeline e pelo comando `slosh plot`)
# =========================================================================
def figuras_video(pasta, freq, tempo, cm_x, cm_y, tanque_mm, amp_left, amp_right,
                  crest_pct, trough_pct, prefixo="064") -> None:
    """As 6 figuras por vídeo do BLOCO 4.9 do V12."""
    plot_amp_lr(tempo, amp_left, amp_right, pasta, freq, prefixo)
    plot_cristas_vales(tempo, crest_pct, trough_pct, pasta, freq, prefixo)
    plot_cm(tempo, cm_x, pasta, freq, prefixo)
    plot_cm_y(tempo, cm_y, pasta, freq, prefixo)
    plot_tanque(tempo, tanque_mm, pasta, freq, prefixo)
    plot_histerese(tanque_mm, cm_x, pasta, freq, prefixo)


def figuras_resposta(pasta, f1_hz, omega, crista_pct, vale_pct, fase_graus, x_hat_pct, y_hat_pct,
                     erro_crista=None, erro_vale=None, erro_fase=None, erro_x=None, erro_y=None) -> None:
    """As 4 curvas de resposta (F4, F9, F10, F10-Y), ordenadas por Ω."""
    om = _arr(omega)
    o = np.argsort(om)
    s = lambda v: None if v is None else _arr(v)[o]  # noqa: E731
    plot_curva_resposta(om[o], s(crista_pct), s(vale_pct), f1_hz, pasta, s(erro_crista), s(erro_vale))
    plot_diagrama_fase(om[o], s(fase_graus), pasta, s(erro_fase))
    plot_curva_cm(om[o], s(x_hat_pct), f1_hz, pasta, s(erro_x))
    if y_hat_pct is not None and np.any(np.isfinite(_arr(y_hat_pct))):
        plot_curva_cm_y(om[o], s(y_hat_pct), f1_hz, pasta, s(erro_y))


def _ler_dat(caminho: Path):
    if not caminho.exists():
        return None
    A = np.loadtxt(caminho)
    return A.reshape(-1, 1) if A.ndim == 1 else A


def figuras_video_de_arquivos(pasta_dados, pasta_imagens, freq, prefixo="064") -> bool:
    """Refaz as 6 figuras de um vídeo a partir dos ``.dat`` por frequência.

    Funciona com as saídas do Python e com as do MATLAB (mesmos nomes e
    formatos). Retorna False se ``dados_movimento_cm_<freq>.dat`` não existir.
    """
    p = Path(pasta_dados)
    cm = _ler_dat(p / f"dados_movimento_cm_{freq}.dat")
    if cm is None:
        return False
    tempo = cm[:, 0]
    n = tempo.size
    nan = np.full(n, np.nan)

    def serie(nome, c):
        A = _ler_dat(p / nome)
        if A is None or A.shape[1] <= c:
            return nan
        v = A[:n, c]
        return np.concatenate([v, np.full(n - v.size, np.nan)]) if v.size < n else v

    figuras_video(
        pasta_imagens, freq, tempo, cm[:, 1],
        cm_y=serie(f"dados_movimento_cm_y_{freq}.dat", 1),
        tanque_mm=serie(f"dados_movimento_tanque_{freq}.dat", 0),
        amp_left=serie(f"dados_amp_lr_{freq}.dat", 1),
        amp_right=serie(f"dados_amp_lr_{freq}.dat", 2),
        crest_pct=serie(f"dados_cristas_vales_{freq}.dat", 1),
        trough_pct=serie(f"dados_cristas_vales_{freq}.dat", 2),
        prefixo=prefixo,
    )
    return True


def _col(A, c):
    return A[:, c] if A is not None and A.shape[1] > c else None


def figuras_resposta_de_arquivos(pasta_dados, pasta_imagens, f1_hz) -> bool:
    """Refaz as 4 curvas de resposta a partir dos ``.dat`` agregados.

    Aceita os arquivos do Python e os do MATLAB (com ou sem colunas de erro).
    Retorna False se ``dados_fase.dat`` não existir.
    """
    p = Path(pasta_dados)
    fase = _ler_dat(p / "dados_fase.dat")
    if fase is None:
        return False
    cm = _ler_dat(p / "dados_cm_total_percent.dat")
    cmy = _ler_dat(p / "dados_cm_y_total_percent.dat")
    sup = _ler_dat(p / "dados_superficie_percent.dat")

    om = fase[:, 0]

    def alinhar(A, c):  # valores de A na mesma ordem de Ω que a fase
        v = _col(A, c)
        if v is None:
            return None
        out = np.full(om.size, np.nan)
        for i, w in enumerate(om):
            j = np.flatnonzero(np.isclose(A[:, 0], w))
            if j.size:
                out[i] = v[j[0]]
        return out

    figuras_resposta(
        pasta_imagens, f1_hz, om,
        crista_pct=alinhar(sup, 1), vale_pct=alinhar(sup, 2),
        fase_graus=fase[:, 1], x_hat_pct=alinhar(cm, 1), y_hat_pct=alinhar(cmy, 1),
        erro_crista=alinhar(sup, 4), erro_vale=alinhar(sup, 5), erro_fase=_col(fase, 2),
        erro_x=alinhar(cm, 2), erro_y=alinhar(cmy, 2),
    )
    return True
