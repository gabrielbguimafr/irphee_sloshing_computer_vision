"""A janela abre, lista a pasta, filtra, navega e mostra a prévia (Qt offscreen)."""

import os

import numpy as np
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, QThreadPool  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="module")
def app():
    QSettings.setDefaultFormat(QSettings.IniFormat)
    a = QApplication.instance() or QApplication([])
    yield a


@pytest.fixture
def janela(app, tmp_path, monkeypatch):
    # não mexe nas pastas recentes reais do usuário
    monkeypatch.setattr("slosh.gui.home._configuracoes",
                        lambda: QSettings(str(tmp_path / "cfg.ini"), QSettings.IniFormat))
    from slosh.gui.main_window import JanelaPrincipal

    j = JanelaPrincipal()
    yield j
    j.close()


def _esperar_previa(app):
    QThreadPool.globalInstance().waitForDone(5000)
    app.processEvents()


def test_abre_pasta_filtra_e_navega(app, janela, tmp_path):
    ensaio = tmp_path / "ensaio"
    (ensaio / "dados_brutos").mkdir(parents=True)
    for n in ["064_4000_0900.mp4", "064_4000_0950.mp4", "notas.txt"]:
        (ensaio / n).write_bytes(b"0")
    np.savetxt(ensaio / "dados_brutos" / "dados_fase.dat", [[0.9, -5.0], [0.95, -140.0]])

    h = janela.inicio
    h.abrir_pasta(ensaio)
    assert h.stack.currentIndex() == 1
    assert h.modelo.rowCount() == 4                      # pasta + 3 arquivos
    assert h.filtro.index(0, 0).data() == "dados_brutos"  # pastas primeiro
    assert "slosh" in janela.windowTitle() and "ensaio" in janela.windowTitle()

    # filtro por categoria e busca
    h.cb_categoria.setCurrentIndex(h.cb_categoria.findData("Vídeos"))
    assert h.filtro.rowCount() == 2
    h.ed_busca.setText("0950")
    assert h.filtro.rowCount() == 1
    h.ed_busca.clear()
    h.cb_categoria.setCurrentIndex(0)

    # entra na subpasta, mostra a prévia do .dat e volta
    h.navegar(ensaio / "dados_brutos")
    assert h.modelo.rowCount() == 1
    h.tabela.setCurrentIndex(h.filtro.index(0, 0))
    _esperar_previa(app)
    assert h.previa.titulo.text() == "dados_fase.dat"
    assert h.previa.stack.currentIndex() == 1
    assert "-1.4" in h.previa.texto.toPlainText()   # np.savetxt grava -1.4e+02
    h.subir()
    assert h.atual == ensaio

    # pasta aberta vai para as recentes
    from slosh.gui.home import pastas_recentes
    assert pastas_recentes()[0] == str(ensaio)


def test_previa_de_video_invalido_nao_quebra(app, janela, tmp_path):
    (tmp_path / "v").mkdir()
    (tmp_path / "v" / "064_1_0900.mp4").write_bytes(b"isto nao e um video")
    h = janela.inicio
    h.abrir_pasta(tmp_path / "v")
    h.tabela.setCurrentIndex(h.filtro.index(0, 0))
    _esperar_previa(app)
    assert h.previa.stack.currentIndex() == 1  # mostra a mensagem de erro, sem exceção
