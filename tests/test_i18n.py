"""Languages of the interface: English (default), Brazilian Portuguese, French."""

import importlib.util
import json
import os
import re
import string
import subprocess
import sys
from pathlib import Path

import pytest

from slosh import i18n

ROOT = Path(__file__).resolve().parents[1]


def _load_tool(name: str):
    """A script of tools/ (not a package): loaded from its file, without touching sys.path."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_i18n_update = _load_tool("i18n_update")
LOCALE = _i18n_update.LOCALE
marked_texts = _i18n_update.marked_texts

LANGS = ("pt_BR", "fr")


@pytest.fixture(autouse=True)
def english_after():
    yield
    i18n.set_language("en")


def _fields(s: str) -> list:
    return sorted((name, spec, conv) for _, name, spec, conv in string.Formatter().parse(s) if name is not None)


def _load(lang: str) -> dict:
    return {k: v for k, v in json.loads((LOCALE / f"{lang}.json").read_text(encoding="utf-8")).items()
            if not k.startswith("_")}


# ----------------------------------------------------------------- catalogs
@pytest.mark.parametrize("lang", LANGS)
def test_every_marked_text_is_translated(lang):
    cat = _load(lang)
    marked = marked_texts()
    missing = [(t, where) for t, where in marked.items() if not cat.get(t)]
    assert not missing, f"{len(missing)} text(s) without {lang} translation (run tools/i18n_update.py): {missing[:5]}"
    stale = sorted(set(cat) - set(marked))
    assert not stale, f"texts no longer in the code (run tools/i18n_update.py): {stale[:5]}"


@pytest.mark.parametrize("lang", LANGS)
def test_translations_keep_the_fields_and_layout(lang):
    bad = []
    for en, t in _load(lang).items():
        if _fields(en) != _fields(t):
            bad.append(("fields", en, t))
        if en.count("\n") != t.count("\n"):
            bad.append(("lines", en, t))
        if (en[:1].isspace(), en[-1:].isspace()) != (t[:1].isspace(), t[-1:].isspace()):
            bad.append(("spaces", en, t))
        html = lambda s: sorted(re.findall(r"</?(?:b|i|a|br|p|tt|code|ul|li|span|div|small)\b[^>]*>", s))  # noqa: E731
        if html(en) != html(t):
            bad.append(("html", en, t))
    assert not bad, bad[:5]


@pytest.mark.parametrize("lang", LANGS)
def test_counts_keep_their_place_in_the_sidebar(lang):
    """The window reads "n/N" just before the ✓ of a step: the translations must keep it there."""
    cat = _load(lang)
    for en in ("Processed {n}/{total}",):
        if en in cat:
            assert cat[en].rstrip().endswith("{n}/{total}"), cat[en]


# ----------------------------------------------------------------- choice of the language
@pytest.mark.parametrize("code, lang", [
    ("pt_BR", "pt_BR"), ("pt-BR", "pt_BR"), ("pt_PT", "pt_BR"), ("pt", "pt_BR"), ("PT_ao", "pt_BR"),
    ("fr", "fr"), ("fr_CA", "fr"), ("fr-BE.UTF-8", "fr"), ("en_GB", "en"), ("en", "en"),
    ("de_DE", None), ("es", None), ("", None), (None, None)])
def test_normalize(code, lang):
    assert i18n.normalize(code) == lang


def test_resolve_order(monkeypatch):
    monkeypatch.setattr(i18n, "system_language", lambda: "fr")
    monkeypatch.delenv("SLOSH_LANG", raising=False)
    assert i18n.resolve("auto") == "fr"                 # the system's
    assert i18n.resolve(None) == "fr"
    assert i18n.resolve("pt_BR") == "pt_BR"             # the setting wins
    monkeypatch.setenv("SLOSH_LANG", "pt_BR")
    assert i18n.resolve("auto") == "pt_BR"              # then SLOSH_LANG
    assert i18n.resolve("en") == "en"
    monkeypatch.setenv("SLOSH_LANG", "de")
    monkeypatch.setattr(i18n, "system_language", lambda: "en")
    assert i18n.resolve("auto") == "en"                 # unknown → English


def test_unknown_system_language_is_english(monkeypatch):
    from PySide6.QtCore import QLocale
    for k in ("LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(QLocale, "system", staticmethod(lambda: QLocale("de_DE")))
    assert i18n.system_language() == "en"
    monkeypatch.setattr(QLocale, "system", staticmethod(lambda: QLocale("pt_PT")))
    assert i18n.system_language() == "pt_BR"


def test_english_is_the_text_itself():
    i18n.set_language("en")
    assert i18n.tr("Processing") == "Processing"
    assert i18n.tr("") == ""
    assert i18n.tr("a text that is not in any catalog") == "a text that is not in any catalog"
    assert i18n.set_language("xx") == "en"


def test_tr_translates_and_falls_back():
    i18n.set_language("fr")
    assert i18n.tr("Processing") == "Traitement"
    assert i18n.tr("a text that is not in any catalog") == "a text that is not in any catalog"
    i18n.set_language("pt_BR")
    assert i18n.tr("Processing") == "Processamento"


def test_trn_plurals_and_other_fields():
    i18n.set_language("en")
    assert i18n.trn(1, "{n} video", "{n} videos") == "1 video"
    assert i18n.trn(0, "{n} video", "{n} videos") == "0 videos"
    assert i18n.trn(3, "{n} file in {f}", "{n} files in {f}").format(f="x") == "3 files in x"
    i18n.set_language("fr")
    assert i18n.trn(0, "{n} video", "{n} videos").startswith("0 ")      # 0 is singular in French
    assert "{f}" in i18n.trn(2, "{n} file in {f}", "{n} files in {f}")  # kept for a later format


# ----------------------------------------------------------------- the window in each language
_BUILD = r"""
import os, sys, tempfile
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QAbstractButton, QLabel
tmp = tempfile.mkdtemp()
QSettings.setDefaultFormat(QSettings.IniFormat)
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tmp)
app = QApplication([])
from slosh import i18n
lang = i18n.init()
import slosh.gui.home as h, slosh.gui.theme as t, slosh.gui.processing as p, slosh.gui.main_window as m
ini = os.path.join(tmp, "s.ini")
for mod in (h, t, p, m):
    mod._settings = lambda *a, **k: QSettings(ini, QSettings.IniFormat)
w = m.MainWindow()
w.show(); app.processEvents()
texts = [b.text() for b in w.findChildren(QAbstractButton)] + [l.text() for l in w.findChildren(QLabel)]
texts += [w.sidebar.item(i).text() for i in range(w.sidebar.count())]
texts += [a.text() for a in w.menuBar().actions()]
print("LANG", lang)
print("SIDEBAR", "|".join(w.sidebar.item(i).text() for i in range(w.sidebar.count())))
print("MENUS", "|".join(a.text() for a in w.menuBar().actions()))
sys.stdout.flush()
os._exit(0)
"""


@pytest.mark.parametrize("lang, step, menu", [("en", "Processing", "&File"), ("pt_BR", "Processamento", "&Arquivo"),
                                              ("fr", "Traitement", "&Fichier")])
def test_the_window_opens_in_each_language(lang, step, menu):
    pytest.importorskip("PySide6")
    env = dict(os.environ, SLOSH_LANG=lang, QT_QPA_PLATFORM="offscreen", PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, "-c", _BUILD], capture_output=True, text=True, encoding="utf-8",
                       env=env, timeout=180, cwd=ROOT)
    out = r.stdout
    assert f"LANG {lang}" in out, r.stderr[-3000:]
    assert "Traceback" not in r.stderr, r.stderr[-3000:]
    side = out.split("SIDEBAR ", 1)[1].splitlines()[0]
    assert step in side
    menus = out.split("MENUS ", 1)[1].splitlines()[0]
    assert menu in menus.split("|")


# ----------------------------------------------------------------- View → Language
@pytest.fixture
def window(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QApplication.instance() or QApplication([])
    path = str(tmp_path / "cfg.ini")
    f = lambda *a, **k: QSettings(path, QSettings.IniFormat)  # noqa: E731
    for mod in ("home", "theme", "processing", "main_window"):
        monkeypatch.setattr(f"slosh.gui.{mod}._settings", f)
    from slosh.gui.main_window import MainWindow
    w = MainWindow()
    w._settings_file = f
    yield w
    w.close()


def test_language_menu_lists_automatic_and_the_three(window):
    acts = window._language_group.actions()
    assert [a.data() for a in acts] == ["auto", "en", "pt_BR", "fr"]
    assert [a.text() for a in acts[1:]] == ["English", "Português (Brasil)", "Français"]
    assert acts[0].isChecked()                          # nothing saved → automatic


def test_choosing_a_language_saves_it_and_offers_a_restart(window, monkeypatch):
    asked = []
    monkeypatch.setattr(type(window), "_exec_box", staticmethod(lambda box: asked.append(box.text()) or 0))
    restarted = []
    monkeypatch.setattr(window, "restart", lambda: restarted.append(True))
    window.set_language("fr")
    assert window._settings_file().value("language") == "fr"
    assert asked and "Français" in asked[0]
    assert not restarted                                # "Later"

    asked.clear()
    window.set_language("en")                           # the language in use: nothing to restart
    assert window._settings_file().value("language") == "en"
    assert not asked
