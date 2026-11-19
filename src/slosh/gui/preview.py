"""Painel de pré-visualização do item selecionado na página inicial.

A leitura (``ler_previa``) não usa Qt e roda numa thread do ``QThreadPool``;
o painel só monta a exibição quando o resultado chega, descartando respostas
de seleções antigas.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QImage, QPixmap
from PySide6.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .scan import CATEGORIAS, Entrada, listar, tamanho_legivel

MAX_LARGURA_QUADRO = 960       # px da miniatura do vídeo
MAX_LINHAS_TEXTO = 60
MAX_CHARS_LINHA = 240


# =========================================================================
# leitura (sem Qt, roda em thread)
# =========================================================================
def _duracao(seg: float) -> str:
    if not np.isfinite(seg) or seg <= 0:
        return "—"
    m, s = divmod(seg, 60)
    return f"{int(m)} min {s:04.1f} s" if m else f"{s:.1f} s"


def _video(p: Path, omega) -> dict:
    import cv2

    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        return {"erro": "O OpenCV não conseguiu abrir este vídeo (codec não suportado?)."}
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or float("nan")
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        cc = int(cap.get(cv2.CAP_PROP_FOURCC))
        codec = "".join(chr((cc >> 8 * i) & 0xFF) for i in range(4)).strip() or "—"
        ok, frame = cap.read()
    finally:
        cap.release()

    img = None
    if ok and frame is not None:
        esc = min(1.0, MAX_LARGURA_QUADRO / frame.shape[1])
        if esc < 1:
            frame = cv2.resize(frame, None, fx=esc, fy=esc, interpolation=cv2.INTER_AREA)
        img = np.ascontiguousarray(frame[..., ::-1])  # BGR -> RGB

    campos = [
        ("Resolução", f"{w} × {h} px"),
        ("Taxa de quadros", f"{fps:.2f} fps" if np.isfinite(fps) else "—"),
        ("Quadros", f"{n:,}".replace(",", ".")),
        ("Duração", _duracao(n / fps if fps else float("nan"))),
        ("Codec", codec),
    ]
    if omega is not None:
        campos.append(("Frequência", f"Ω = {omega:.3f}"))
    return {"imagem": img, "campos": campos, "legenda": "Primeiro quadro do vídeo"}


def _calibracao(p: Path) -> dict:
    from scipy.io import loadmat

    S = loadmat(p)

    def v(k):
        if k not in S or np.asarray(S[k]).size == 0:
            return None
        return float(np.asarray(S[k]).ravel()[0])

    campos = []
    if p.name == "offsets_paredes.mat":
        L, R = v("offset_L_px"), v("offset_R_px")
        if L is not None and R is not None:
            campos += [
                ("Parede esquerda", f"{L:+.0f} px do centro"),
                ("Parede direita", f"{R:+.0f} px do centro"),
                ("Largura entre paredes", f"{R - L:.0f} px"),
            ]
        tl = S.get("tpl_paredes_L")
        if tl is not None and np.asarray(tl).size:
            campos.append(("Templates dos dots", "×".join(map(str, np.asarray(tl).shape)) + " px"))
        dica = ("Gerado pelos 4 cliques da calibração interativa: as duas paredes "
                "internas e os dois dots.")
    else:
        yref, cen, px = v("y_ref_local"), v("ref_centro_global"), v("px_to_mm_calib")
        if yref is not None:
            campos.append(("Linha d'água em repouso", f"linha {yref:.0f} da ROI"))
        if cen is not None:
            campos.append(("Centro do tanque em repouso", f"coluna {cen:.1f}"))
        if px is not None:
            campos.append(("Escala", f"{px:.6f} mm/px"))
        # escala implícita pelas paredes (mesma pasta), se houver
        par = p.with_name("offsets_paredes.mat")
        if px is not None and par.is_file():
            P = loadmat(par)
            try:
                larg = float(np.ravel(P["offset_R_px"])[0] - np.ravel(P["offset_L_px"])[0])
                campos.append(("Largura das paredes nessa escala", f"{larg * px:.1f} mm"))
            except (KeyError, IndexError):
                pass
        if all(k in S for k in ("cal_y_dot_min", "cal_y_dot_max")):
            campos.append(("ROI dos dots (y)", f"{v('cal_y_dot_min'):.0f} – {v('cal_y_dot_max'):.0f} px"))
        realce = v("cal_usar_realce_dot")
        campos.append(("Realce dos dots", "não registrado" if realce is None else ("sim" if realce else "não")))
        dica = "Gerado a partir do vídeo de decaimento, com o líquido em repouso."
    return {"campos": campos, "texto": dica}


def _mat_generico(p: Path) -> dict:
    from scipy.io import whosmat

    try:
        vs = whosmat(p)
    except Exception as e:  # noqa: BLE001 (ex.: .mat v7.3/HDF5)
        return {"erro": f"Não foi possível ler as variáveis: {e}"}
    linhas = [f"{n:<28s} {'×'.join(map(str, s)):>14s}  {c}" for n, s, c in vs]
    return {"campos": [("Variáveis", str(len(vs)))], "texto": "\n".join(linhas)}


def _npz(p: Path) -> dict:
    with np.load(p, allow_pickle=False) as z:
        linhas = []
        for k in z.files:
            a = z[k]
            forma = "escalar" if a.ndim == 0 else "×".join(map(str, a.shape))
            linhas.append(f"{k:<20s} {forma:>14s}  {a.dtype}")
    return {"campos": [("Arrays", str(len(linhas)))], "texto": "\n".join(linhas)}


def _texto(p: Path, contar_dat: bool) -> dict:
    linhas, n_linhas, n_col = [], 0, None
    with open(p, "r", encoding="utf-8", errors="replace") as fh:
        for linha in fh:
            if n_linhas < MAX_LINHAS_TEXTO:
                s = linha.rstrip("\n")
                linhas.append(s if len(s) <= MAX_CHARS_LINHA else s[:MAX_CHARS_LINHA] + " …")
            if contar_dat and n_col is None and linha.strip():
                n_col = len(linha.split())
            n_linhas += 1
    campos = [("Linhas", f"{n_linhas:,}".replace(",", "."))]
    if contar_dat and n_col is not None:
        campos.append(("Colunas", str(n_col)))
        if p.name.startswith("dados_eta_perfil_"):
            campos.append(("Conteúdo", "η(x, t): linhas = posição x, colunas = quadros"))
    if n_linhas > MAX_LINHAS_TEXTO:
        linhas.append(f"… ({n_linhas - MAX_LINHAS_TEXTO} linhas a mais)")
    return {"campos": campos, "texto": "\n".join(linhas), "mono": True}


def _pasta(p: Path) -> dict:
    itens = listar(p)
    cont = {c: 0 for c in CATEGORIAS}
    for it in itens:
        cont[it.categoria] += 1
    campos = [(c, str(n)) for c, n in cont.items() if n]
    return {"campos": campos or [("Conteúdo", "pasta vazia")],
            "texto": "Clique duas vezes para entrar na pasta."}


def ler_previa(ent: Entrada) -> dict:
    """Informações para exibir o item. Nunca levanta exceção: devolve {'erro': ...}."""
    p = ent.caminho
    try:
        if ent.tipo == "pasta":
            return _pasta(p)
        if ent.tipo.startswith("video"):
            return _video(p, ent.omega)
        if ent.tipo == "imagem":
            return {"arquivo_imagem": str(p)}
        if ent.tipo == "calibracao":
            return _calibracao(p)
        if p.suffix.lower() == ".mat":
            return _mat_generico(p)
        if ent.tipo == "npz":
            return _npz(p)
        if p.suffix.lower() == ".dat":
            return _texto(p, contar_dat=True)
        if ent.tipo in ("config", "texto"):
            return _texto(p, contar_dat=False)
        return {"texto": "Sem pré-visualização para este tipo de arquivo."}
    except Exception as e:  # noqa: BLE001
        return {"erro": f"{type(e).__name__}: {e}"}


# =========================================================================
# widgets
# =========================================================================
class _Sinais(QObject):
    pronto = Signal(int, object)


class _Tarefa(QRunnable):
    def __init__(self, ident: int, ent: Entrada, sinais: _Sinais):
        super().__init__()
        self.ident, self.ent, self.sinais = ident, ent, sinais

    def run(self):
        self.sinais.pronto.emit(self.ident, ler_previa(self.ent))


class ImagemAjustavel(QLabel):
    """QLabel que reescala a imagem para caber, mantendo a proporção."""

    def __init__(self):
        super().__init__()
        self._orig: QPixmap | None = None
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setMinimumHeight(120)

    def definir(self, pix: QPixmap | None):
        self._orig = pix
        self._atualizar()

    def resizeEvent(self, ev):  # noqa: N802 (API Qt)
        super().resizeEvent(ev)
        self._atualizar()

    def _atualizar(self):
        if self._orig is None or self._orig.isNull():
            self.clear()
            return
        self.setPixmap(self._orig.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))


class PainelPrevia(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._ident = 0
        self._ent: Entrada | None = None
        self._sinais = _Sinais()
        self._sinais.pronto.connect(self._receber)
        self._pool = QThreadPool.globalInstance()

        self.titulo = QLabel()
        self.titulo.setObjectName("previaTitulo")
        self.titulo.setWordWrap(True)
        self.subtitulo = QLabel()
        self.subtitulo.setObjectName("previaSubtitulo")

        self.stack = QStackedWidget()
        vazio = QLabel("Selecione um arquivo para ver os detalhes.")
        vazio.setAlignment(Qt.AlignCenter)
        vazio.setObjectName("textoSuave")
        self.stack.addWidget(vazio)

        det = QWidget()
        dl = QVBoxLayout(det)
        dl.setContentsMargins(0, 0, 0, 0)
        self.imagem = ImagemAjustavel()
        self.legenda = QLabel()
        self.legenda.setObjectName("textoSuave")
        self.legenda.setAlignment(Qt.AlignCenter)
        self.form = QFormLayout()
        self.form.setLabelAlignment(Qt.AlignRight)
        self.dica = QLabel()          # observação curta (não ocupa a caixa de texto)
        self.dica.setObjectName("textoSuave")
        self.dica.setWordWrap(True)
        self.texto = QPlainTextEdit()
        self.texto.setReadOnly(True)
        self.texto.setLineWrapMode(QPlainTextEdit.NoWrap)
        dl.addWidget(self.imagem, 3)
        dl.addWidget(self.legenda)
        dl.addLayout(self.form)
        dl.addWidget(self.dica)
        dl.addWidget(self.texto, 2)
        dl.addStretch(0)
        self.stack.addWidget(det)

        self.bt_abrir = QPushButton("Abrir com o programa padrão")
        self.bt_abrir.clicked.connect(self._abrir_externo)
        self.bt_abrir.setEnabled(False)
        bts = QHBoxLayout()
        bts.addStretch(1)
        bts.addWidget(self.bt_abrir)

        lay = QVBoxLayout(self)
        lay.addWidget(self.titulo)
        lay.addWidget(self.subtitulo)
        lay.addWidget(self.stack, 1)
        lay.addLayout(bts)
        self.limpar()

    # ------------------------------------------------------------------
    def limpar(self):
        self._ident += 1
        self._ent = None
        self.titulo.setText("Pré-visualização")
        self.subtitulo.setText("")
        self.stack.setCurrentIndex(0)
        self.bt_abrir.setEnabled(False)

    def mostrar(self, ent: Entrada):
        self._ident += 1
        self._ent = ent
        self.titulo.setText(ent.nome)
        info = [ent.rotulo]
        if ent.tamanho is not None:
            info.append(tamanho_legivel(ent.tamanho))
        self.subtitulo.setText(" · ".join(info) + " · carregando…")
        self.bt_abrir.setEnabled(not ent.eh_pasta)
        self._pool.start(_Tarefa(self._ident, ent, self._sinais))

    def _receber(self, ident: int, dados: dict):
        if ident != self._ident or self._ent is None:
            return  # resposta de uma seleção antiga
        self.subtitulo.setText(self.subtitulo.text().replace(" · carregando…", ""))
        self._limpar_form()

        pix = None
        if dados.get("imagem") is not None:
            a = dados["imagem"]
            qimg = QImage(a.data, a.shape[1], a.shape[0], 3 * a.shape[1], QImage.Format_RGB888).copy()
            pix = QPixmap.fromImage(qimg)
        elif dados.get("arquivo_imagem"):
            pix = QPixmap(dados["arquivo_imagem"])
            if not pix.isNull():
                self.form.addRow("Dimensões:", QLabel(f"{pix.width()} × {pix.height()} px"))
        self.imagem.definir(pix)
        self.imagem.setVisible(pix is not None)
        self.legenda.setText(dados.get("legenda", ""))
        self.legenda.setVisible(bool(dados.get("legenda")) and pix is not None)

        if "erro" in dados:
            rot = QLabel(dados["erro"])
            rot.setWordWrap(True)
            rot.setObjectName("textoErro")
            self.form.addRow(rot)
        for chave, valor in dados.get("campos", []):
            v = QLabel(valor)
            v.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.form.addRow(f"{chave}:", v)

        txt = dados.get("texto")
        curto = bool(txt) and not dados.get("mono") and "\n" not in txt and len(txt) < 300
        self.dica.setText(txt if curto else "")
        self.dica.setVisible(curto)
        if curto:
            txt = None
        self.texto.setVisible(bool(txt))
        # sem caixa de texto, um espaço elástico mantém o formulário no topo
        self.layout_detalhe_elastico(not txt and pix is None)
        if txt:
            f = QFont("Consolas" if dados.get("mono") else self.font().family())
            f.setStyleHint(QFont.Monospace if dados.get("mono") else QFont.AnyStyle)
            self.texto.setFont(f)
            self.texto.setPlainText(txt)
            self.texto.setLineWrapMode(QPlainTextEdit.NoWrap if dados.get("mono") else QPlainTextEdit.WidgetWidth)
        self.stack.setCurrentIndex(1)

    def layout_detalhe_elastico(self, ativo: bool):
        lay = self.stack.widget(1).layout()
        lay.setStretch(lay.count() - 1, 1 if ativo else 0)

    def _limpar_form(self):
        while self.form.rowCount():
            self.form.removeRow(0)

    def _abrir_externo(self):
        if self._ent is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._ent.caminho)))
