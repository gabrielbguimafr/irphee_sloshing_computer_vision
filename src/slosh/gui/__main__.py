"""``python -m slosh.gui [pasta]`` — abre a interface (usado pelos lançadores).

Com ``pythonw`` (Windows, sem console) ``sys.stdout``/``sys.stderr`` são
``None``; qualquer ``print`` de uma biblioteca derrubaria o programa, então
eles são redirecionados para o nada.
"""

import os
import sys

for _nome in ("stdout", "stderr"):
    if getattr(sys, _nome) is None:
        setattr(sys, _nome, open(os.devnull, "w", encoding="utf-8"))

from .app import main  # noqa: E402

sys.exit(main())
