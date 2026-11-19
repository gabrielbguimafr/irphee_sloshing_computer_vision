"""Janela principal: barra lateral com as etapas + páginas."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from .home import PaginaInicial

# Etapas do fluxo. Só "Início" existe por enquanto; as outras aparecem
# desabilitadas para mostrar o caminho da integração.
ETAPAS = [
    ("Início", "Abrir a pasta do ensaio e ver os arquivos", True),
    ("Configuração", "ROIs, frequências e janelas de tempo (em breve)", False),
    ("Calibração", "Paredes, repouso e escala (em breve)", False),
    ("Processamento", "Rodar a análise com acompanhamento (em breve)", False),
    ("Resultados", "Curvas de resposta e gráficos (em breve)", False),
]


class JanelaPrincipal(QMainWindow):
    def __init__(self):
        super().__init__()
        self.resize(1360, 820)
        self.setMinimumSize(980, 600)

        self.inicio = PaginaInicial()
        self.inicio.pasta_mudou.connect(self._pasta_mudou)
        self.inicio.mensagem.connect(lambda m: self.statusBar().showMessage(m, 6000))

        self.paginas = QStackedWidget()
        self.paginas.addWidget(self.inicio)

        self.lateral = QListWidget()
        self.lateral.setObjectName("lateral")
        self.lateral.setFixedWidth(200)
        self.lateral.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for nome, dica, ativa in ETAPAS:
            it = QListWidgetItem(nome)
            it.setToolTip(dica)
            if not ativa:
                it.setFlags(it.flags() & ~Qt.ItemIsEnabled & ~Qt.ItemIsSelectable)
            self.lateral.addItem(it)
        self.lateral.setCurrentRow(0)
        self.lateral.currentRowChanged.connect(lambda i: i == 0 and self.paginas.setCurrentIndex(0))

        marca = QLabel("slosh")
        marca.setObjectName("marca")
        aviso = QLabel("As etapas em cinza chegam nas próximas versões.")
        aviso.setObjectName("textoSuave")
        aviso.setWordWrap(True)
        versao = QLabel(f"v{__version__}")
        versao.setObjectName("textoSuave")
        col = QVBoxLayout()
        col.setContentsMargins(0, 14, 0, 10)
        col.addWidget(marca)
        col.addWidget(self.lateral, 1)
        col.addWidget(aviso)
        col.addSpacing(6)
        col.addWidget(versao)
        painel = QWidget()
        painel.setObjectName("painelLateral")
        painel.setLayout(col)

        centro = QWidget()
        h = QHBoxLayout(centro)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(painel)
        h.addWidget(self.paginas, 1)
        self.setCentralWidget(centro)

        self._menus()
        self._pasta_mudou(None)
        self.statusBar().showMessage("Pronto. Abra a pasta de um ensaio (Ctrl+O).")

    def _menus(self):
        m = self.menuBar().addMenu("&Arquivo")
        a = QAction("&Abrir pasta…", self, shortcut=QKeySequence.Open, triggered=self.inicio.escolher_pasta)
        m.addAction(a)
        m.addAction(QAction("A&tualizar", self, shortcut=QKeySequence.Refresh, triggered=self.inicio.atualizar))
        m.addSeparator()
        m.addAction(QAction("&Sair", self, shortcut=QKeySequence.Quit, triggered=self.close))
        aj = self.menuBar().addMenu("Aj&uda")
        aj.addAction(QAction("&Sobre o slosh", self, triggered=self._sobre))

    def _pasta_mudou(self, pasta: Path | None):
        self.setWindowTitle(f"slosh — {pasta}" if pasta else "slosh")
        if pasta:
            self.statusBar().showMessage(str(pasta))

    def _sobre(self):
        QMessageBox.about(
            self, "Sobre o slosh",
            f"<b>slosh</b> v{__version__}<br><br>"
            "Análise de sloshing por visão computacional: rastreamento do tanque, "
            "detecção da superfície livre, centro de massa, fase e curvas de resposta.<br><br>"
            "Metodologia: Bäuerlein &amp; Avila (2021), <i>J. Fluid Mech.</i> 925, A22.",
        )
