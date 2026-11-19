"""Página inicial: abrir a pasta de um ensaio e ver o que há nela."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QFileInfo, QFileSystemWatcher, QSettings, QSortFilterProxyModel, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFileIconProvider,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QStyle,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from .preview import PainelPrevia
from .scan import CATEGORIAS, Entrada, Resumo, listar, resumir, tamanho_legivel

PAPEL_ENTRADA = Qt.UserRole        # objeto Entrada (coluna 0)
PAPEL_ORDEM = Qt.UserRole + 1      # valor bruto para ordenar
MAX_RECENTES = 8
COLUNAS = ["Nome", "Tipo", "Ω", "Tamanho", "Modificado"]


def _configuracoes() -> QSettings:
    return QSettings("slosh", "slosh-gui")


def pastas_recentes() -> list[str]:
    v = _configuracoes().value("recentes", [])
    v = [v] if isinstance(v, str) else list(v or [])
    return [p for p in v if Path(p).is_dir()]


def _lembrar_pasta(p: Path) -> None:
    lst = [str(p)] + [q for q in pastas_recentes() if Path(q) != p]
    _configuracoes().setValue("recentes", lst[:MAX_RECENTES])


# =========================================================================
class _Filtro(QSortFilterProxyModel):
    """Filtra por categoria e texto; pastas sempre antes dos arquivos."""

    def __init__(self):
        super().__init__()
        self.categoria = ""   # "" = todas
        self.busca = ""
        self.setSortRole(PAPEL_ORDEM)

    def definir(self, categoria: str, busca: str):
        # Qt >= 6.10 marca invalidateFilter() como obsoleto; usa a API nova se existir
        novo = hasattr(self, "beginFilterChange")
        if novo:
            self.beginFilterChange()
        self.categoria, self.busca = categoria, busca
        if novo:
            self.endFilterChange()
        else:
            self.invalidateFilter()

    def _ent(self, linha, pai) -> Entrada:
        return self.sourceModel().index(linha, 0, pai).data(PAPEL_ENTRADA)

    def filterAcceptsRow(self, linha, pai):  # noqa: N802 (API Qt)
        e = self._ent(linha, pai)
        if self.categoria and e.categoria != self.categoria:
            return False
        return not self.busca or self.busca in e.nome.lower()

    def lessThan(self, a, b):  # noqa: N802
        ea, eb = a.siblingAtColumn(0).data(PAPEL_ENTRADA), b.siblingAtColumn(0).data(PAPEL_ENTRADA)
        if ea.eh_pasta != eb.eh_pasta:
            # pastas primeiro em qualquer sentido de ordenação
            return ea.eh_pasta if self.sortOrder() == Qt.AscendingOrder else eb.eh_pasta
        va, vb = a.data(PAPEL_ORDEM), b.data(PAPEL_ORDEM)
        if va is None or vb is None:
            return (va is None) < (vb is None)
        return va < vb


# =========================================================================
class PaginaInicial(QWidget):
    pasta_mudou = Signal(object)        # Path atual (ou None)
    mensagem = Signal(str)              # texto para a barra de status

    def __init__(self, parent=None):
        super().__init__(parent)
        self.raiz: Path | None = None
        self.atual: Path | None = None
        self._itens: list[Entrada] = []
        self._icones = QFileIconProvider()

        self._vigia = QFileSystemWatcher(self)
        self._vigia.directoryChanged.connect(lambda _p: self._timer_atualizar.start())
        self._timer_atualizar = QTimer(self)   # agrupa várias mudanças seguidas na pasta
        self._timer_atualizar.setSingleShot(True)
        self._timer_atualizar.setInterval(400)
        self._timer_atualizar.timeout.connect(self.atualizar)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._montar_boas_vindas())
        self.stack.addWidget(self._montar_navegador())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.stack)

        QShortcut(QKeySequence(Qt.Key_Backspace), self.tabela, activated=self.subir)

    # ------------------------------------------------------------------ montagem
    def _montar_boas_vindas(self) -> QWidget:
        w = QWidget()
        cart = QWidget()
        cart.setObjectName("cartao")
        cart.setMaximumWidth(620)
        c = QVBoxLayout(cart)
        c.setSpacing(12)
        t = QLabel("slosh")
        t.setObjectName("tituloGrande")
        s = QLabel("Análise de sloshing por visão computacional.\n"
                   "Abra a pasta de um ensaio para ver os vídeos, a calibração e os resultados.")
        s.setObjectName("textoSuave")
        s.setWordWrap(True)
        bt = QPushButton("Abrir pasta…")
        bt.setObjectName("primario")
        bt.setCursor(Qt.PointingHandCursor)
        bt.clicked.connect(self.escolher_pasta)
        self.rot_recentes = QLabel("Pastas recentes")
        self.rot_recentes.setObjectName("secao")
        self.lista_recentes = QListWidget()
        self.lista_recentes.setObjectName("recentes")
        self.lista_recentes.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.lista_recentes.setTextElideMode(Qt.ElideMiddle)   # C:\Users\…\1465
        self.lista_recentes.itemActivated.connect(lambda it: self.abrir_pasta(it.data(Qt.UserRole)))
        c.addWidget(t)
        c.addWidget(s)
        c.addSpacing(6)
        c.addWidget(bt, 0, Qt.AlignLeft)
        c.addSpacing(10)
        c.addWidget(self.rot_recentes)
        c.addWidget(self.lista_recentes)

        lay = QVBoxLayout(w)
        lay.addStretch(1)
        h = QHBoxLayout()
        h.addStretch(1)
        h.addWidget(cart, 3)
        h.addStretch(1)
        lay.addLayout(h, 4)
        lay.addStretch(1)
        self._preencher_recentes()
        return w

    def _montar_navegador(self) -> QWidget:
        w = QWidget()
        st = self.style()

        # barra de caminho
        self.bt_subir = QPushButton(st.standardIcon(QStyle.SP_FileDialogToParent), "")
        self.bt_subir.setToolTip("Pasta acima (Backspace)")
        self.bt_subir.clicked.connect(self.subir)
        self.bt_atualizar = QPushButton(st.standardIcon(QStyle.SP_BrowserReload), "")
        self.bt_atualizar.setToolTip("Atualizar (F5)")
        self.bt_atualizar.clicked.connect(self.atualizar)
        self.rot_caminho = QLabel()
        self.rot_caminho.setObjectName("caminho")
        self.rot_caminho.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.bt_explorador = QPushButton("Abrir no explorador")
        self.bt_explorador.clicked.connect(
            lambda: self.atual and QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.atual))))
        bt_outra = QPushButton("Abrir outra pasta…")
        bt_outra.clicked.connect(self.escolher_pasta)
        barra = QHBoxLayout()
        barra.addWidget(self.bt_subir)
        barra.addWidget(self.bt_atualizar)
        barra.addWidget(self.rot_caminho, 1)
        barra.addWidget(self.bt_explorador)
        barra.addWidget(bt_outra)

        # resumo do ensaio
        self.caixa_resumo = QHBoxLayout()
        self.caixa_resumo.setSpacing(8)
        resumo = QWidget()
        resumo.setLayout(self.caixa_resumo)

        # filtros
        self.cb_categoria = QComboBox()
        self.cb_categoria.addItem("Todos os tipos", "")
        for c in CATEGORIAS:
            self.cb_categoria.addItem(c, c)
        self.cb_categoria.currentIndexChanged.connect(self._aplicar_filtro)
        self.ed_busca = QLineEdit()
        self.ed_busca.setPlaceholderText("Buscar pelo nome…")
        self.ed_busca.setClearButtonEnabled(True)
        self.ed_busca.textChanged.connect(self._aplicar_filtro)
        self.rot_contagem = QLabel()
        self.rot_contagem.setObjectName("textoSuave")
        filtros = QHBoxLayout()
        filtros.addWidget(QLabel("Mostrar:"))
        filtros.addWidget(self.cb_categoria)
        filtros.addWidget(self.ed_busca, 1)
        filtros.addWidget(self.rot_contagem)

        # tabela + prévia
        self.modelo = QStandardItemModel(0, len(COLUNAS))
        self.modelo.setHorizontalHeaderLabels(COLUNAS)
        self.filtro = _Filtro()
        self.filtro.setSourceModel(self.modelo)
        self.tabela = QTableView()
        self.tabela.setModel(self.filtro)
        self.tabela.setSortingEnabled(True)
        self.tabela.sortByColumn(0, Qt.AscendingOrder)
        self.tabela.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tabela.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tabela.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tabela.setShowGrid(False)
        self.tabela.setAlternatingRowColors(True)
        self.tabela.verticalHeader().hide()
        self.tabela.setWordWrap(False)
        self.tabela.setTextElideMode(Qt.ElideMiddle)
        cab = self.tabela.horizontalHeader()
        cab.setSectionResizeMode(0, QHeaderView.Stretch)
        cab.setSectionResizeMode(1, QHeaderView.Interactive)   # "Tipo": largura fixa, ajustável
        cab.resizeSection(1, 190)
        for i in range(2, len(COLUNAS)):
            cab.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        cab.setMinimumSectionSize(48)
        self.tabela.selectionModel().currentRowChanged.connect(self._selecionou)
        # activated = duplo clique ou Enter: entra na pasta / abre o arquivo
        self.tabela.activated.connect(lambda _i: self._ativar_atual())

        self.previa = PainelPrevia()
        div = QSplitter(Qt.Horizontal)
        div.addWidget(self.tabela)
        div.addWidget(self.previa)
        div.setStretchFactor(0, 3)
        div.setStretchFactor(1, 2)
        div.setSizes([760, 440])

        lay = QVBoxLayout(w)
        lay.addLayout(barra)
        lay.addWidget(resumo)
        lay.addLayout(filtros)
        lay.addWidget(div, 1)
        return w

    # ------------------------------------------------------------------ pastas
    def escolher_pasta(self):
        inicio = str(self.atual or (pastas_recentes() or [str(Path.home())])[0])
        p = QFileDialog.getExistingDirectory(self, "Abrir pasta do ensaio", inicio)
        if p:
            self.abrir_pasta(p)

    def abrir_pasta(self, pasta):
        pasta = Path(pasta)
        if not pasta.is_dir():
            self.mensagem.emit(f"Pasta não encontrada: {pasta}")
            self._preencher_recentes()
            return
        self.raiz = pasta
        _lembrar_pasta(pasta)
        self._preencher_recentes()
        self.navegar(pasta)
        self.stack.setCurrentIndex(1)

    def navegar(self, pasta: Path):
        if self.atual is not None and str(self.atual) in self._vigia.directories():
            self._vigia.removePath(str(self.atual))
        self.atual = Path(pasta)
        self._vigia.addPath(str(self.atual))
        self.ed_busca.clear()
        self.atualizar()
        self.pasta_mudou.emit(self.atual)

    def subir(self):
        if self.atual is not None and self.atual.parent != self.atual:
            anterior = self.atual.name
            self.navegar(self.atual.parent)
            self._selecionar_nome(anterior)

    def atualizar(self):
        if self.atual is None:
            return
        sel = self._entrada_atual()
        nome_sel = sel.nome if sel else None
        try:
            self._itens = listar(self.atual)
        except OSError as e:
            self.mensagem.emit(f"Não foi possível ler a pasta: {e}")
            self._itens = []
        self._preencher_tabela()
        self._preencher_resumo(resumir(self.atual, self._itens))
        self.rot_caminho.setText(str(self.atual))
        self.bt_subir.setEnabled(self.atual.parent != self.atual)
        if nome_sel:
            self._selecionar_nome(nome_sel)
        else:
            self.previa.limpar()

    # ------------------------------------------------------------------ tabela
    def _preencher_tabela(self):
        self.tabela.setSortingEnabled(False)
        self.modelo.removeRows(0, self.modelo.rowCount())
        for e in self._itens:
            nome = QStandardItem(self._icones.icon(QFileInfo(str(e.caminho))), e.nome)
            nome.setData(e, PAPEL_ENTRADA)
            nome.setData(e.nome.lower(), PAPEL_ORDEM)
            nome.setToolTip(str(e.caminho))
            tipo = QStandardItem(e.rotulo)
            tipo.setData(e.rotulo, PAPEL_ORDEM)
            if e.omega is not None:
                om = QStandardItem(f"{e.omega:.3f}")
                om.setData(e.omega, PAPEL_ORDEM)
            elif e.tipo == "video_decaimento":
                om = QStandardItem("decaimento")
                om.setData(9.0, PAPEL_ORDEM)
            else:
                om = QStandardItem("")
                om.setData(None, PAPEL_ORDEM)
            tam = QStandardItem(tamanho_legivel(e.tamanho))
            tam.setData(e.tamanho, PAPEL_ORDEM)
            tam.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            mod = QStandardItem(datetime.fromtimestamp(e.modificado).strftime("%d/%m/%Y %H:%M") if e.modificado else "")
            mod.setData(e.modificado, PAPEL_ORDEM)
            self.modelo.appendRow([nome, tipo, om, tam, mod])
        self.tabela.setSortingEnabled(True)
        self._atualizar_contagem()

    def _aplicar_filtro(self):
        self.filtro.definir(self.cb_categoria.currentData(), self.ed_busca.text().strip().lower())
        self._atualizar_contagem()

    def _atualizar_contagem(self):
        n, total = self.filtro.rowCount(), self.modelo.rowCount()
        self.rot_contagem.setText(f"{n} de {total} itens" if n != total else f"{total} itens")

    def _entrada_atual(self) -> Entrada | None:
        if not hasattr(self, "tabela"):
            return None
        i = self.tabela.currentIndex()
        return i.siblingAtColumn(0).data(PAPEL_ENTRADA) if i.isValid() else None

    def _selecionar_nome(self, nome: str):
        for r in range(self.filtro.rowCount()):
            i = self.filtro.index(r, 0)
            if i.data(PAPEL_ENTRADA).nome == nome:
                self.tabela.setCurrentIndex(i)
                self.tabela.scrollTo(i)
                return

    def _selecionou(self, atual, _anterior):
        e = atual.siblingAtColumn(0).data(PAPEL_ENTRADA) if atual.isValid() else None
        if e is None:
            self.previa.limpar()
        else:
            self.previa.mostrar(e)

    def _ativar_atual(self):
        e = self._entrada_atual()
        if e is None:
            return
        if e.eh_pasta:
            self.navegar(e.caminho)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(e.caminho)))

    # ------------------------------------------------------------------ resumo
    def _chip(self, texto: str, estado: str = "", dica: str = "") -> QLabel:
        c = QLabel(texto)
        c.setObjectName("chip")
        c.setProperty("estado", estado)
        if dica:
            c.setToolTip(dica)
        return c

    def _preencher_resumo(self, r: Resumo):
        while self.caixa_resumo.count():
            it = self.caixa_resumo.takeAt(0)
            if it.widget():
                it.widget().hide()          # some já; o deleteLater só roda no próximo ciclo
                it.widget().deleteLater()

        nv = len(r.videos_freq)
        if nv:
            om = r.omegas
            self.caixa_resumo.addWidget(self._chip(
                f"{nv} vídeo{'s' if nv > 1 else ''} de frequência · Ω {om[0]:.3f}–{om[-1]:.3f}", "ok",
                "\n".join(f"{v.nome}  (Ω = {v.omega:.3f})" for v in r.videos_freq)))
        else:
            self.caixa_resumo.addWidget(self._chip("Nenhum vídeo de frequência nesta pasta"))

        if r.videos_decaimento:
            self.caixa_resumo.addWidget(self._chip(
                f"Decaimento: {r.videos_decaimento[0].nome}", "ok",
                "Vídeo com o motor desligado, usado na calibração do repouso."))
        elif nv:
            self.caixa_resumo.addWidget(self._chip(
                "Sem vídeo de decaimento", "aviso",
                "Esperado: <prefixo>_<freq>d.mp4 (motor desligado no fim), usado na calibração."))

        if r.calibracao_completa:
            onde = {p.parent.name for p in r.calibracao.values()}
            self.caixa_resumo.addWidget(self._chip(
                "Calibração encontrada" + (f" em {', '.join(sorted(onde))}" if onde != {r.pasta.name} else ""),
                "ok", "\n".join(str(p) for p in r.calibracao.values())))
        elif r.calibracao:
            falta = [n for n in ("calibracao_decaimento.mat", "offsets_paredes.mat") if n not in r.calibracao]
            self.caixa_resumo.addWidget(self._chip(f"Calibração incompleta: falta {', '.join(falta)}", "aviso"))
        elif nv:
            self.caixa_resumo.addWidget(self._chip(
                "Sem calibração", "aviso", "Procurado nesta pasta e nas subpastas diretas."))

        if r.pastas_resultado:
            nomes = [p.name if p != r.pasta else "esta pasta" for p in r.pastas_resultado]
            self.caixa_resumo.addWidget(self._chip(
                f"Resultados em: {', '.join(nomes)}", "", "\n".join(str(p) for p in r.pastas_resultado)))
        if r.configs:
            self.caixa_resumo.addWidget(self._chip(
                f"{len(r.configs)} configuração(ões) .toml", "", "\n".join(p.name for p in r.configs)))
        self.caixa_resumo.addStretch(1)

    # ------------------------------------------------------------------ recentes
    def _preencher_recentes(self):
        self.lista_recentes.clear()
        rec = pastas_recentes()
        for p in rec:
            it = QListWidgetItem(self._icones.icon(QFileIconProvider.IconType.Folder), f"{Path(p).name}    —    {p}")
            it.setData(Qt.UserRole, p)
            it.setToolTip(p)
            self.lista_recentes.addItem(it)
        self.rot_recentes.setVisible(bool(rec))
        self.lista_recentes.setVisible(bool(rec))
