"""Ponto de entrada da interface: ``slosh-gui [pasta]`` ou ``slosh gui [pasta]``."""

from __future__ import annotations

import sys

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


def _rgba(c: QColor, alpha: float) -> str:
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


def folha_de_estilo(pal: QPalette) -> str:
    """QSS derivado da paleta do sistema: funciona no tema claro e no escuro."""
    texto = pal.color(QPalette.WindowText)
    janela = pal.color(QPalette.Window)
    destaque = pal.color(QPalette.Highlight)
    escuro = janela.lightness() < 128
    ok, aviso, erro = ("#6cc070", "#e0a030", "#ff7b72") if escuro else ("#1e7d32", "#9a6400", "#c62828")
    suave = _rgba(texto, 0.62)
    return f"""
    #painelLateral {{ background: {_rgba(texto, 0.045)}; border-right: 1px solid {_rgba(texto, 0.10)}; }}
    #marca {{ font-size: 18pt; font-weight: 700; padding: 0 20px 10px 20px; }}
    #lateral {{ background: transparent; border: none; outline: 0; font-size: 10.5pt; }}
    #lateral::item {{ padding: 9px 14px; margin: 1px 10px; border-radius: 6px; }}
    #lateral::item:selected {{ background: {destaque.name()}; color: {pal.color(QPalette.HighlightedText).name()}; }}
    #lateral::item:disabled {{ color: {_rgba(texto, 0.38)}; }}
    #painelLateral QLabel#textoSuave {{ padding: 0 20px; }}

    #tituloGrande {{ font-size: 30pt; font-weight: 700; }}
    #secao {{ font-weight: 600; margin-top: 4px; }}
    #textoSuave, #previaSubtitulo {{ color: {suave}; }}
    #textoErro {{ color: {erro}; }}
    #previaTitulo {{ font-size: 12pt; font-weight: 600; }}
    #caminho {{ font-size: 10.5pt; padding: 0 6px; }}

    QPushButton#primario {{
        background: {destaque.name()}; color: {pal.color(QPalette.HighlightedText).name()};
        border: none; border-radius: 6px; padding: 9px 22px; font-size: 11pt; font-weight: 600;
    }}
    QPushButton#primario:hover {{ background: {destaque.lighter(115).name()}; }}

    QListWidget#recentes {{ border: 1px solid {_rgba(texto, 0.12)}; border-radius: 6px; }}
    QListWidget#recentes::item {{ padding: 7px 6px; }}

    QLabel#chip {{
        border: 1px solid {_rgba(texto, 0.18)}; border-radius: 11px;
        padding: 3px 11px; background: {_rgba(texto, 0.04)};
    }}
    QLabel#chip[estado="ok"]    {{ color: {ok};    border-color: {ok}; }}
    QLabel#chip[estado="aviso"] {{ color: {aviso}; border-color: {aviso}; }}

    QTableView {{ border: 1px solid {_rgba(texto, 0.12)}; }}
    QTableView::item {{ padding: 3px 6px; }}
    """


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("slosh")
    app.setOrganizationName("slosh")
    app.setStyle("Fusion")
    app.setStyleSheet(folha_de_estilo(app.palette()))

    from .main_window import JanelaPrincipal  # depois do QApplication

    janela = JanelaPrincipal()
    pasta = next((a for a in argv[1:] if not a.startswith("-")), None)
    if pasta:
        janela.inicio.abrir_pasta(pasta)
    janela.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
