"""Visualização frame a frame da detecção (equivalente ao MOSTRAR_FRAMES do V12).

Desenha, sobre a ROI da superfície, o mesmo que a PARTE 5 do COD_IRPHE_V12.m:

- líquido pintado em cor translúcida, do perfil detectado até ``y_max_busca``;
- parede interna calibrada (azul-claro) e limite da detecção com a margem do
  menisco (ciano);
- perfil final da superfície (vermelho);
- linha d'água em repouso ``y_ref`` (laranja tracejado);
- centro do tanque no frame (verde tracejado), meio da ROI (cinza pontilhado)
  e centro calibrado em repouso (magenta pontilhado);
- dots rastreados (círculos verdes);
- centro de massa do líquido (ponto azul): x pelo CM horizontal, y pelo CM
  vertical, então o ponto oscila nas duas direções.

Usa Matplotlib (o OpenCV do pacote é a versão *headless*, sem janelas).
Teclas na janela: ``espaço`` pausa/continua, ``→`` avança um frame quando
pausado, ``q``/``Esc`` fecha a visualização (o processamento continua).
"""

from __future__ import annotations

import numpy as np

# Cor do líquido por modo de detecção (R, G, B), igual ao BLOCO 0 do V12.
COR_LIQUIDO = {"V_drop": (255, 180, 0)}  # âmbar
COR_PADRAO = (200, 50, 200)              # púrpura (S_rise, RG_rise, M_rise, M_zero_cross)

AZUL_PAREDE = (80 / 255, 180 / 255, 1.0)
CIANO = (0.0, 220 / 255, 220 / 255)
LARANJA = (1.0, 0.5, 0.0)


def overlay_liquido(roi_rgb: np.ndarray, perfil: np.ndarray, y_max: int, cor, alpha: float = 0.55) -> np.ndarray:
    """Pinta o líquido em cor translúcida sobre a ROI.

    Em cada coluna com perfil válido, pinta as linhas de ``round(perfil[col])``
    até ``y_max`` (exclusivo), misturando ``alpha·cor + (1−alpha)·imagem``.
    Colunas com perfil NaN (fora das paredes) ficam intactas.

    roi_rgb : imagem (H, W, 3) uint8
    perfil  : (W,) linha da superfície em px (0-based), NaN onde não há detecção
    """
    img = roi_rgb.astype(np.float32)  # cópia
    h, w = img.shape[:2]
    y_max = int(min(max(y_max, 0), h))
    topo = np.full(w, y_max, dtype=np.int64)  # topo = y_max -> nada pintado
    ok = np.isfinite(perfil)
    topo[ok] = np.clip(np.floor(perfil[ok] + 0.5).astype(np.int64), 0, y_max)
    linhas = np.arange(h)[:, None]
    mask = (linhas >= topo[None, :]) & (linhas < y_max)
    img[mask] = alpha * np.asarray(cor, np.float32) + (1.0 - alpha) * img[mask]
    return img.astype(np.uint8)


class FrameViewer:
    """Janela que acompanha a detecção frame a frame."""

    def __init__(self, modo_filtro: str = "V_drop", passo: int = 1, alpha: float = 0.55):
        import matplotlib.pyplot as plt  # import tardio: o resto do pacote não precisa de GUI

        self.plt = plt
        self.cor = COR_LIQUIDO.get(modo_filtro, COR_PADRAO)
        self.modo = modo_filtro
        self.passo = max(1, int(passo))
        self.alpha = alpha
        self.ativo = True
        self.pausado = False
        self._avancar = False
        self._n = 0
        self._a = None  # artistas reaproveitados entre frames

        plt.ion()
        self.fig, self.ax = plt.subplots(figsize=(11, 8))
        try:
            self.fig.canvas.manager.set_window_title("slosh — detecção frame a frame")
        except AttributeError:
            pass
        self.fig.canvas.mpl_connect("key_press_event", self._tecla)
        self.fig.canvas.mpl_connect("close_event", lambda _ev: self._desativar())
        print("  [visualização] espaço = pausa/continua | → = próximo frame (pausado) | q = fecha a janela")

    # ------------------------------------------------------------------ teclas
    def _tecla(self, ev):
        if ev.key == " ":
            self.pausado = not self.pausado
            self._atualizar_titulo()
            self.fig.canvas.draw_idle()
        elif ev.key in ("right", "n"):
            self._avancar = True
        elif ev.key in ("q", "escape"):
            self.fechar()

    def _desativar(self):
        self.ativo = False

    def fechar(self):
        if self.ativo:
            self.ativo = False
            self.plt.close(self.fig)

    # ------------------------------------------------------------------ vídeo
    def novo_video(self):
        """Recria os artistas (a largura da ROI pode mudar entre frequências)."""
        self._n = 0
        if self.ativo:
            self.ax.clear()
        self._a = None

    def _criar(self, img, w):
        ax = self.ax
        a = {}
        a["im"] = ax.imshow(img, interpolation="nearest")
        a["parede_l"] = ax.axvline(0, color=AZUL_PAREDE, lw=1.2)
        a["parede_r"] = ax.axvline(0, color=AZUL_PAREDE, lw=1.2)
        a["det_l"] = ax.axvline(0, color=CIANO, lw=1.2)
        a["det_r"] = ax.axvline(0, color=CIANO, lw=1.2)
        a["perfil"], = ax.plot(np.arange(w), np.full(w, np.nan), "r", lw=2)
        a["yref"] = ax.axhline(0, color=LARANJA, ls="--", lw=2)
        a["meio"] = ax.axvline(0, color=(0, 1, 0), ls="--", lw=1.5)
        a["meio_roi"] = ax.axvline(w / 2, color=(0.5, 0.5, 0.5), ls=":")
        a["centro_cal"] = ax.axvline(0, color=(1, 0.5, 1), ls=":", lw=0.8)
        a["dots"], = ax.plot([], [], "o", mfc="none", mec=(0, 1, 0), ms=6, mew=2)
        a["cm"], = ax.plot([], [], "o", color="b", mfc="b", ms=7)
        ax.set_xlim(-0.5, w - 0.5)
        ax.set_ylim(img.shape[0] - 0.5, -0.5)
        ax.set_axis_off()
        # margem fixa em cima para o título de duas linhas (tight_layout cortava)
        self.fig.subplots_adjust(left=0.01, right=0.99, bottom=0.01, top=0.92)
        self._a = a

    def _atualizar_titulo(self):
        if self.ativo and getattr(self, "_titulo", None):
            self.ax.set_title(self._titulo + ("    [PAUSADO]" if self.pausado else ""), fontsize=10)

    @staticmethod
    def _vx(linha, x):
        linha.set_xdata([x, x])

    # ------------------------------------------------------------------ frame
    def mostrar(self, *, freq, k, fps, roi_rgb, perfil, y_max, y_ref, mid, col_l, col_r,
                parede_l, parede_r, centro_cal, dots_xy, cm_xy, cm_mm):
        """Desenha um frame. Coordenadas em px 0-based da ROI da superfície."""
        if not self.ativo:
            return
        self._n += 1
        if (self._n - 1) % self.passo:
            return

        img = overlay_liquido(roi_rgb, perfil, y_max, self.cor, self.alpha)
        w = img.shape[1]
        if self._a is None:
            self._criar(img, w)
        a = self._a
        a["im"].set_data(img)
        a["perfil"].set_ydata(perfil)
        a["yref"].set_ydata([y_ref, y_ref])
        for nome, x in (("parede_l", parede_l), ("parede_r", parede_r), ("det_l", col_l),
                        ("det_r", col_r), ("meio", mid), ("centro_cal", centro_cal)):
            self._vx(a[nome], x)
        xs = [p[0] for p in dots_xy]
        ys = [p[1] for p in dots_xy]
        a["dots"].set_data(xs, ys)
        if np.all(np.isfinite(cm_xy)):
            a["cm"].set_data([cm_xy[0]], [cm_xy[1]])
        else:
            a["cm"].set_data([], [])

        # Título com valores 1-based, como na tela do MATLAB
        self._titulo = (
            f"{freq} | frame {k} | t = {k / fps:.2f} s | y_ref = {y_ref + 1:.0f} | "
            f"L = {col_l + 1} R = {col_r + 1} | {self.modo}\n"
            f"CM: x = {cm_mm[0]:+.2f} mm   y = {cm_mm[1]:+.2f} mm"
        )
        self._atualizar_titulo()
        self.fig.canvas.draw_idle()
        self.plt.pause(0.001)

        # Pausa: espera continuar, avançar um frame ou fechar
        while self.ativo and self.pausado and not self._avancar:
            self.plt.pause(0.05)
        self._avancar = False
