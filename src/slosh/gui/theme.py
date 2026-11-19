"""Temas da interface: escuro, claro ou seguir o sistema.

A paleta é definida explicitamente (não depende do que o sistema reporta), e a
folha de estilo (QSS) é derivada dela, então todos os widgets e realces mudam
juntos. Em Qt >= 6.8 o esquema de cores também é informado ao sistema, o que
deixa a barra de título do Windows escura no tema escuro.
"""

from __future__ import annotations

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

TEMAS = {"escuro": "Escuro", "claro": "Claro", "sistema": "Seguir o sistema"}
TEMA_PADRAO = "escuro"


# =========================================================================
# preferência salva
# =========================================================================
def _ajustes() -> QSettings:
    return QSettings("slosh", "slosh-gui")


def tema_salvo() -> str:
    t = str(_ajustes().value("tema", TEMA_PADRAO))
    return t if t in TEMAS else TEMA_PADRAO


def salvar_tema(tema: str) -> None:
    _ajustes().setValue("tema", tema)


# =========================================================================
# paletas
# =========================================================================
def _paleta(cores: dict, desabilitado: QColor) -> QPalette:
    p = QPalette()
    for papel, cor in cores.items():
        p.setColor(papel, QColor(cor))
    for papel in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, papel, desabilitado)
    p.setColor(QPalette.Disabled, QPalette.Highlight, QColor(cores[QPalette.Mid]))
    p.setColor(QPalette.Disabled, QPalette.HighlightedText, desabilitado)
    return p


def paleta_escura() -> QPalette:
    return _paleta({
        QPalette.Window: "#1f2023",
        QPalette.WindowText: "#e4e6eb",
        QPalette.Base: "#17181b",
        QPalette.AlternateBase: "#222428",
        QPalette.Text: "#e4e6eb",
        QPalette.PlaceholderText: "#8a8e95",
        QPalette.Button: "#2b2d32",
        QPalette.ButtonText: "#e4e6eb",
        QPalette.BrightText: "#ff6b6b",
        QPalette.Highlight: "#3d8fd9",
        QPalette.HighlightedText: "#ffffff",
        QPalette.Link: "#6eaaff",
        QPalette.LinkVisited: "#b48cff",
        QPalette.ToolTipBase: "#2b2d32",
        QPalette.ToolTipText: "#e4e6eb",
        QPalette.Light: "#3a3d43",
        QPalette.Midlight: "#30333a",
        QPalette.Mid: "#3a3d43",
        QPalette.Dark: "#121315",
        QPalette.Shadow: "#000000",
    }, QColor("#73777e"))


def paleta_clara() -> QPalette:
    return _paleta({
        QPalette.Window: "#efeff1",
        QPalette.WindowText: "#1d1f23",
        QPalette.Base: "#ffffff",
        QPalette.AlternateBase: "#f5f6f8",
        QPalette.Text: "#1d1f23",
        QPalette.PlaceholderText: "#7a7e85",
        QPalette.Button: "#f5f5f7",
        QPalette.ButtonText: "#1d1f23",
        QPalette.BrightText: "#c62828",
        QPalette.Highlight: "#2f7fc8",
        QPalette.HighlightedText: "#ffffff",
        QPalette.Link: "#1a5fb4",
        QPalette.LinkVisited: "#6a3fb4",
        QPalette.ToolTipBase: "#ffffe1",
        QPalette.ToolTipText: "#1d1f23",
        QPalette.Light: "#ffffff",
        QPalette.Midlight: "#e3e4e8",
        QPalette.Mid: "#b8bbc2",
        QPalette.Dark: "#8c9099",
        QPalette.Shadow: "#5a5d63",
    }, QColor("#9a9da4"))


def _sistema_esta_escuro(app: QApplication) -> bool:
    hints = app.styleHints()
    if hasattr(hints, "colorScheme"):
        return hints.colorScheme() == Qt.ColorScheme.Dark
    return app.style().standardPalette().color(QPalette.Window).lightness() < 128


# =========================================================================
# folha de estilo derivada da paleta
# =========================================================================
def _rgba(c: QColor, alpha: float) -> str:
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


def folha_de_estilo(pal: QPalette) -> str:
    """QSS derivado da paleta: funciona no tema claro e no escuro."""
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
    QToolTip {{ color: {pal.color(QPalette.ToolTipText).name()};
                background: {pal.color(QPalette.ToolTipBase).name()};
                border: 1px solid {_rgba(texto, 0.25)}; padding: 4px; }}
    """


# =========================================================================
# aplicação
# =========================================================================
def aplicar_tema(app: QApplication, tema: str) -> str:
    """Aplica ``'escuro'``, ``'claro'`` ou ``'sistema'``. Retorna o tema efetivo."""
    if tema not in TEMAS:
        tema = TEMA_PADRAO
    hints = app.styleHints()
    if hasattr(hints, "setColorScheme"):   # Qt >= 6.8: barra de título do Windows acompanha
        esquema = {"escuro": Qt.ColorScheme.Dark, "claro": Qt.ColorScheme.Light,
                   "sistema": Qt.ColorScheme.Unknown}[tema]
        hints.setColorScheme(esquema)

    efetivo = tema
    if tema == "sistema":
        efetivo = "escuro" if _sistema_esta_escuro(app) else "claro"
    pal = paleta_escura() if efetivo == "escuro" else paleta_clara()
    app.setPalette(pal)
    app.setStyleSheet(folha_de_estilo(pal))
    return efetivo
