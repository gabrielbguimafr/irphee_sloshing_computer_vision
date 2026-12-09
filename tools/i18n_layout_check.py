"""Does every text of the interface fit, in every language? ``python tools/i18n_layout_check.py``

Opens the main window in each language (English, Brazilian Portuguese, French) at the size of a
1920 × 1080 screen at 125 % (1536 × 816, the window maximized), shows every page and lists every
button, check box, label, tab, group title, sidebar step and table header whose text is cut
(narrower than its text needs). Run it on the real platform, not ``QT_QPA_PLATFORM=offscreen``:
the fonts there are not those of the system, so it measures wrong.

Options: ``--lang pt_BR`` (one language), ``--size 1536x816`` (logical pixels; run with
``QT_SCALE_FACTOR`` so that the window fits the screen), ``--folder DIR`` (a folder of videos to
open on Home), ``--config FILE`` (a configuration to load on Configuration and Processing).
The settings of the program are not touched (a temporary .ini file). Exit code 1 when a text is cut.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LANGS = ("en", "pt_BR", "fr")
AMP = chr(1)
NEWLINE = chr(10)


def check_one(lang: str, size: tuple[int, int], folder: str | None, config: str | None) -> list[dict]:
    os.environ["SLOSH_LANG"] = lang
    tmp = Path(tempfile.mkdtemp(prefix="slosh_layout_"))
    os.environ["SLOSH_THUMBS"] = str(tmp / "thumbs")
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtWidgets import (QAbstractButton, QApplication, QCheckBox, QGroupBox, QHeaderView, QLabel,
                                   QPushButton, QRadioButton, QScrollArea, QStyle, QTabBar, QTabWidget, QToolButton)
    ini = str(tmp / "settings.ini")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp))
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    from slosh import i18n
    i18n.init()
    import slosh.gui.calibration_page as m_cal
    import slosh.gui.export_dialog as m_exp
    import slosh.gui.home as m_home
    import slosh.gui.main_window as m_main
    import slosh.gui.processing as m_proc
    import slosh.gui.theme as m_theme
    for m in (m_cal, m_exp, m_home, m_main, m_proc, m_theme):
        m._settings = lambda *_a, **_k: QSettings(ini, QSettings.IniFormat)
    m_theme.apply_theme(app, "light")

    def pump(s=0.3):
        t0 = time.time()
        while time.time() - t0 < s:
            app.processEvents()
            time.sleep(0.01)

    w = m_main.MainWindow()
    w._confirm_discard = lambda *a, **k: True
    w.resize(*size)
    w.show()
    pump(1.0)
    if folder:
        w.home.open_folder(Path(folder))
    if config:
        w.processing.load_config(Path(config))
        w.configuration.open(Path(config))
    pump(1.0)

    def button_need(b) -> int:
        """Width the text of the button needs (not the minimum width of the style)."""
        fm = b.fontMetrics()
        label = b.text().replace("&&", AMP).replace("&", "").replace(AMP, "&")
        text = fm.horizontalAdvance(label)
        icon = (b.iconSize().width() + 4) if not b.icon().isNull() else 0
        st = b.style()
        if isinstance(b, (QCheckBox, QRadioButton)):
            ind = st.pixelMetric(QStyle.PM_IndicatorWidth if isinstance(b, QCheckBox)
                                 else QStyle.PM_ExclusiveIndicatorWidth, None, b)
            return ind + st.pixelMetric(QStyle.PM_CheckBoxLabelSpacing, None, b) + text + icon
        pad = 2 * st.pixelMetric(QStyle.PM_ButtonMargin, None, b) if isinstance(b, QPushButton) else 6
        menu = 8 if isinstance(b, QToolButton) and b.menu() is not None else 0
        return text + icon + pad + menu

    def label_need(lab) -> int:
        t = lab.text()
        rich = lab.textFormat() == Qt.RichText or (lab.textFormat() == Qt.AutoText and "<" in t)
        if rich:
            return lab.sizeHint().width()
        m = lab.contentsMargins()
        return (max(lab.fontMetrics().horizontalAdvance(x) for x in t.split(NEWLINE))
                + m.left() + m.right() + 2 * lab.margin())

    cut: list[dict] = []

    def where(widget) -> str:
        names = []
        p = widget
        while p is not None and len(names) < 3:
            if p.objectName():
                names.append(p.objectName())
            p = p.parentWidget()
        return "/".join(reversed(names)) or type(widget).__name__

    def visit(page_name: str):
        win = w
        for b in win.findChildren(QAbstractButton):
            if not (b.isVisibleTo(win) and b.text().strip()):
                continue
            if isinstance(b, QToolButton) and b.toolButtonStyle() == Qt.ToolButtonIconOnly and not b.icon().isNull():
                continue                                  # the text is not shown (matplotlib toolbars)
            need = button_need(b)
            if b.width() < need:
                cut.append({"page": page_name, "kind": type(b).__name__, "text": b.text(),
                            "has": b.width(), "needs": need, "where": where(b)})
        for lab in win.findChildren(QLabel):
            t = lab.text().strip()
            if not (lab.isVisibleTo(win) and t and not lab.wordWrap() and lab.pixmap().isNull()):
                continue
            if t == "—":                                  # an empty value: no text to cut
                continue
            need = label_need(lab)
            if lab.width() + 1 < need:
                cut.append({"page": page_name, "kind": "QLabel", "text": t[:80], "has": lab.width(),
                            "needs": need, "where": where(lab)})
        for sa in win.findChildren(QScrollArea):
            inner = sa.widget()
            if (sa.isVisibleTo(win) and inner is not None and sa.widgetResizable()
                    and inner.minimumSizeHint().width() > sa.viewport().width() + 1):
                cut.append({"page": page_name, "kind": "scrollarea", "text": "(panel wider than its area)",
                            "has": sa.viewport().width(), "needs": inner.minimumSizeHint().width(),
                            "where": where(sa)})
        for tb in win.findChildren(QTabBar):
            if not tb.isVisibleTo(win):
                continue
            for i in range(tb.count()):
                if tb.tabRect(i).width() + 1 < tb.tabSizeHint(i).width():
                    cut.append({"page": page_name, "kind": "tab", "text": tb.tabText(i), "has": tb.tabRect(i).width(),
                                "needs": tb.tabSizeHint(i).width(), "where": where(tb)})
        for g in win.findChildren(QGroupBox):
            if g.isVisibleTo(win) and g.title() and g.width() < g.fontMetrics().horizontalAdvance(g.title()) + 20:
                cut.append({"page": page_name, "kind": "group", "text": g.title(), "has": g.width(),
                            "needs": g.fontMetrics().horizontalAdvance(g.title()) + 20, "where": where(g)})
        for h in win.findChildren(QHeaderView):
            if not h.isVisibleTo(win) or h.orientation() != Qt.Horizontal or h.model() is None:
                continue
            for i in range(h.count()):
                if h.isSectionHidden(i):
                    continue
                text = str(h.model().headerData(i, Qt.Horizontal) or "")
                need = h.fontMetrics().horizontalAdvance(text) + 2
                if text and h.sectionSize(i) < need and h.sectionResizeMode(i) != QHeaderView.Stretch:
                    cut.append({"page": page_name, "kind": "header", "text": text, "has": h.sectionSize(i),
                                "needs": need, "where": where(h)})

    side = w.sidebar
    for row in range(side.count()):
        it = side.item(row)
        has = side.visualItemRect(it).width() - 2 * (14 + 10) - 8    # padding, margin (theme.py), text margin
        need = side.fontMetrics().horizontalAdvance(it.text())
        if need > has:
            cut.append({"page": "sidebar", "kind": "step", "text": it.text(), "has": has,
                        "needs": need, "where": "sidebar"})
    for row in range(side.count()):
        if not (side.item(row).flags() & Qt.ItemIsEnabled):
            continue
        side.setCurrentRow(row)
        pump(0.6)
        name = side.item(row).text()
        for r2 in range(side.count()):
            it2 = side.item(r2)
            has = side.visualItemRect(it2).width() - 2 * (14 + 10) - 8
            if side.fontMetrics().horizontalAdvance(it2.text()) > has:
                cut.append({"page": "sidebar", "kind": "step", "text": it2.text(), "has": has,
                            "needs": side.fontMetrics().horizontalAdvance(it2.text()), "where": "sidebar"})
        if row == 0 and folder:
            tabs = w.home.findChild(QTabWidget)
            for i in range(tabs.count() if tabs else 0):
                tabs.setCurrentIndex(i)
                pump(0.4)
                visit(f"{name} · {tabs.tabText(i)}")
        visit(name)
    seen, out = set(), []
    for c in cut:
        k = (c["page"].split(" · ")[0], c["kind"], c["text"])
        if k not in seen:
            seen.add(k)
            out.append(c)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", choices=LANGS)
    ap.add_argument("--size", default="1536x816")
    ap.add_argument("--folder")
    ap.add_argument("--config")
    ap.add_argument("--json", action="store_true", help="(internal) one language, JSON on stdout")
    a = ap.parse_args()
    size = tuple(int(x) for x in a.size.lower().split("x"))
    if a.json:
        print(json.dumps(check_one(a.lang, size, a.folder, a.config), ensure_ascii=False))
        sys.stdout.flush()
        os._exit(0)
    bad = 0
    for lang in ([a.lang] if a.lang else LANGS):        # one process per language: texts are read at start-up
        cmd = [sys.executable, __file__, "--json", "--lang", lang, "--size", a.size]
        cmd += ["--folder", a.folder] if a.folder else []
        cmd += ["--config", a.config] if a.config else []
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=300, env=env)
        lines = [x for x in r.stdout.splitlines() if x.startswith("[")]
        if not lines:
            print(f"{lang}: the check did not run")
            print(r.stderr[-2000:])
            bad += 1
            continue
        cut = json.loads(lines[-1])
        print(f"{lang}: {len(cut)} text(s) cut")
        for c in cut:
            print(f"   {c['page']:<28} {c['kind']:<12} has {c['has']:>4} px, needs {c['needs']:>4}  {c['text']!r}"
                  f"  ({c['where']})")
        bad += bool(cut)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
