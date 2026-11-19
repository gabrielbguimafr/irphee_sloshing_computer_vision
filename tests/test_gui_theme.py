"""Temas da interface (Qt offscreen)."""

import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtGui import QPalette  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    a.setStyle("Fusion")
    yield a


@pytest.fixture
def ajustes(tmp_path, monkeypatch):
    ini = str(tmp_path / "cfg.ini")
    f = lambda: QSettings(ini, QSettings.IniFormat)  # noqa: E731
    monkeypatch.setattr("slosh.gui.tema._ajustes", f)
    monkeypatch.setattr("slosh.gui.home._configuracoes", f)
    return f


def _escura(app):
    return app.palette().color(QPalette.Window).lightness() < 128


def test_paletas_e_folha_de_estilo(app):
    from slosh.gui.tema import aplicar_tema

    assert aplicar_tema(app, "escuro") == "escuro" and _escura(app)
    assert "#6cc070" in app.styleSheet()          # verde do tema escuro
    assert aplicar_tema(app, "claro") == "claro" and not _escura(app)
    assert "#1e7d32" in app.styleSheet()          # verde do tema claro
    assert aplicar_tema(app, "sistema") in ("escuro", "claro")
    assert aplicar_tema(app, "inexistente") == "escuro"   # cai no padrão


def test_padrao_e_escuro_e_preferencia_e_lembrada(app, ajustes):
    from slosh.gui.tema import salvar_tema, tema_salvo

    assert tema_salvo() == "escuro"
    salvar_tema("claro")
    assert tema_salvo() == "claro"


def test_menu_troca_o_tema(app, ajustes):
    from slosh.gui.main_window import JanelaPrincipal
    from slosh.gui.tema import aplicar_tema, tema_salvo

    aplicar_tema(app, tema_salvo())
    j = JanelaPrincipal()
    marcada = next(a for a in j._grupo_tema.actions() if a.isChecked())
    assert marcada.data() == "escuro" and _escura(app)

    j.trocar_tema("claro")
    assert tema_salvo() == "claro" and not _escura(app)
    # trocar de "sistema" para "escuro" não pode ser desfeito pelo aviso do sistema
    j.trocar_tema("sistema")
    j.trocar_tema("escuro")
    j._sistema_mudou_tema()
    assert tema_salvo() == "escuro" and _escura(app)
    j.close()
