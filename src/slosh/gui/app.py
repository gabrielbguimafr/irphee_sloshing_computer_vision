"""Ponto de entrada da interface: ``slosh-gui [pasta]`` ou ``slosh gui [pasta]``."""

from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from .tema import aplicar_tema, folha_de_estilo, tema_salvo  # noqa: F401 (folha_de_estilo: API pública)


def _instalar_aviso_de_erro():
    """Mostra erros inesperados numa janela. Aberto pelo lançador (pythonw) não
    há console, então sem isso um erro faria a interface sumir sem explicação."""
    anterior = sys.excepthook

    def gancho(tipo, valor, tb):
        texto = "".join(traceback.format_exception(tipo, valor, tb))
        try:
            caixa = QMessageBox(QMessageBox.Critical, "slosh — erro inesperado",
                                f"{tipo.__name__}: {valor}")
            caixa.setInformativeText("A operação foi interrompida; o programa continua aberto.")
            caixa.setDetailedText(texto)
            caixa.exec()
        except Exception:  # noqa: BLE001
            pass
        anterior(tipo, valor, tb)

    sys.excepthook = gancho


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("slosh")
    app.setOrganizationName("slosh")
    app.setStyle("Fusion")
    aplicar_tema(app, tema_salvo())   # padrão: escuro
    _instalar_aviso_de_erro()

    from .main_window import JanelaPrincipal  # depois do QApplication

    janela = JanelaPrincipal()
    # pasta passada na linha de comando ou arrastada sobre o lançador;
    # se for um arquivo (ex.: um vídeo), abre a pasta onde ele está
    alvo = next((a for a in argv[1:] if not a.startswith("-")), None)
    if alvo:
        p = Path(alvo)
        janela.inicio.abrir_pasta(p.parent if p.is_file() else p)
    janela.show()

    # só para testes automáticos dos lançadores: fecha sozinho após N ms
    sair_ms = os.environ.get("SLOSH_GUI_TESTE_SAIR_MS")
    if sair_ms:
        QTimer.singleShot(int(sair_ms), app.quit)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
