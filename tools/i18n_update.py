"""Keeps the translation files in step with the code: ``python tools/i18n_update.py``.

Reads every text marked in ``src/slosh`` — ``tr("…")``, ``N_("…")``, ``trn(n, "…", "…")`` —
and updates ``src/slosh/locale/<lang>.json``: a text new in the code is added with an empty
translation (to be filled in), a text no longer in the code is removed. The translations already
there are kept. Prints how many texts each language still misses.

``--check`` only reports (exit code 1 when something is missing or stale); the test suite does the
same check (tests/test_i18n.py).
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "slosh"
LOCALE = SRC / "locale"
LANGS = ("pt_BR", "fr")


def marked_texts(src: Path = SRC) -> dict[str, str]:
    """text → "file:line" of its first use, for every text marked in the code."""
    out: dict[str, str] = {}
    for p in sorted(src.rglob("*.py")):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call):
                continue
            name = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
            args = (n.args[:1] if name in ("tr", "N_") else n.args[1:3] if name == "trn" else [])
            for a in args:
                if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value:
                    out.setdefault(a.value, f"{p.relative_to(src.parent)}:{a.lineno}")
    return out


def main() -> int:
    check = "--check" in sys.argv
    texts = marked_texts()
    bad = False
    for lang in LANGS:
        path = LOCALE / f"{lang}.json"
        old = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        old.pop("_about", None)
        missing = [t for t in texts if not old.get(t)]
        stale = [t for t in old if t not in texts]
        print(f"{lang}: {len(texts)} texts, {len(missing)} without translation, {len(stale)} no longer used")
        bad |= bool(missing or stale)
        if not check:
            new = {"_about": "English text of the interface → its translation. Keys: tools/i18n_update.py."}
            new.update({t: old.get(t, "") for t in sorted(texts, key=str.lower)})
            LOCALE.mkdir(exist_ok=True)
            path.write_text(json.dumps(new, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 1 if (check and bad) else 0


if __name__ == "__main__":
    sys.exit(main())
