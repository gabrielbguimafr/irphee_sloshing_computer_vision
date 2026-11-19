"""Ponto de entrada da interface: ``slosh-gui [pasta]`` ou ``slosh gui [pasta]``."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from .tema import aplicar_tema, folha_de_estilo, tema_salvo  # noqa: F401 (folha_de_estilo: API pública)


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("slosh")
    app.setOrganizationName("slosh")
    app.setStyle("Fusion")
    aplicar_tema(app, tema_salvo())   # padrão: escuro

    from .main_window import JanelaPrincipal  # depois do QApplication

    janela = JanelaPrincipal()
    pasta = next((a for a in argv[1:] if not a.startswith("-")), None)
    if pasta:
        janela.inicio.abrir_pasta(pasta)
    janela.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
