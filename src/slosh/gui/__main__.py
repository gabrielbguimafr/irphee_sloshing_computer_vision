"""``python -m slosh.gui [folder]`` — opens the interface (used by the launchers).

With ``pythonw`` (Windows, no console) ``sys.stdout``/``sys.stderr`` are
``None``; any ``print`` from a library would crash the program, so they are
redirected to the null device.
"""

import os
import sys

for _name in ("stdout", "stderr"):
    if getattr(sys, _name) is None:
        setattr(sys, _name, open(os.devnull, "w", encoding="utf-8"))

from .app import main  # noqa: E402

sys.exit(main())
