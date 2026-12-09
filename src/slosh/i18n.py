"""Languages of the interface: English (the source), Brazilian Portuguese and French.

Every text the interface shows goes through :func:`tr` with its English text as
the key: ``tr("Open the videos folder…")``. Texts with values use named fields,
filled in after the translation: ``tr("Processed {n}/{total}").format(n=…, total=…)``.
The translations are JSON files (``locale/pt_BR.json``, ``locale/fr.json``),
English text → translated text; a text that is missing there stays in English.
``tests/test_i18n.py`` checks that every text marked in the code has a
translation in both files, with the same ``{fields}``.

The language is chosen once, at start-up (:func:`init`), before the pages are
built: the setting of the user (View → Language), else ``SLOSH_LANG``, else the
language of the system — any Portuguese → pt_BR, any French → fr, the rest →
English. Changing it takes effect at the next start.

The technical log of the processing (also printed by the command line) stays in
English. No Qt here except the system locale in :func:`system_language`.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

LANGUAGES = {"en": "English", "pt_BR": "Português (Brasil)", "fr": "Français"}
DEFAULT = "en"
_LOCALE_DIR = Path(__file__).with_name("locale")
_current = DEFAULT


def normalize(code: str | None) -> str | None:
    """'pt-BR', 'pt_PT', 'pt' → 'pt_BR'; 'fr_CA', 'fr-BE' → 'fr'; 'en_US' → 'en'; anything else → None."""
    if not code:
        return None
    c = str(code).strip().replace("-", "_").lower()
    if c.startswith("pt"):
        return "pt_BR"
    if c.startswith("fr"):
        return "fr"
    if c.startswith("en"):
        return "en"
    return None


def system_language() -> str:
    """The language of the system, as one of :data:`LANGUAGES` (English when it is none of them)."""
    names: list[str] = []
    try:
        from PySide6.QtCore import QLocale
        loc = QLocale.system()
        names = list(loc.uiLanguages()) + [loc.name()]
    except Exception:  # noqa: BLE001 — no Qt (command line): the environment only
        pass
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if os.environ.get(var):
            names.append(os.environ[var].split(".")[0])
    for n in names:
        lang = normalize(n)
        if lang:
            return lang
    return DEFAULT


def resolve(setting: str | None = None) -> str:
    """The language to use: ``setting`` ("auto" or a code), else ``SLOSH_LANG``, else the system's."""
    for v in (setting, os.environ.get("SLOSH_LANG")):
        if v and str(v).lower() != "auto":
            lang = normalize(v)
            if lang:
                return lang
    return system_language()


@lru_cache(maxsize=None)
def catalog(lang: str) -> dict[str, str]:
    """English text → translation for ``lang`` (empty for English or a missing file)."""
    if lang == DEFAULT:
        return {}
    p = _LOCALE_DIR / f"{lang}.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, str) and v and not k.startswith("_")}


def set_language(lang: str) -> str:
    """Sets the language of :func:`tr` (an unknown code → English). Returns the language set."""
    global _current
    _current = normalize(lang) or DEFAULT
    return _current


def language() -> str:
    return _current


def init(setting: str | None = None) -> str:
    """At start-up, before the interface is built: the language from the setting / environment / system."""
    return set_language(resolve(setting))


def tr(text: str) -> str:
    """``text`` (English) in the language of the interface; itself when there is no translation."""
    if _current == DEFAULT or not text:
        return text
    return catalog(_current).get(text, text)


def trn(n: int, one: str, many: str) -> str:
    """A count with its noun: ``trn(n, "1 video", "{n} videos")`` → "1 video", "3 videos" (translated;
    French and Portuguese use the singular for 0 and 1 too)."""
    single = n == 1 or (_current in ("fr", "pt_BR") and n == 0)
    return tr(one if single else many).format_map(_KeepOthers(n=n))


class _KeepOthers(dict):
    """For :func:`trn`: fields other than {n} stay as they are, to be filled by another .format()."""

    def __missing__(self, key):
        return "{" + key + "}"


def N_(text: str) -> str:  # noqa: N802 — the gettext name
    """Marks a text of a table that is translated where it is shown (``tr(name)``), not where it is
    defined: it stays English as a key (``show_step("Processing")``). Returns ``text`` unchanged."""
    return text
