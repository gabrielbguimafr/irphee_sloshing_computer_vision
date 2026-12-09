"""Saving the figure of the Results page for a report, an article or slides.

A preset gives the size (in cm: one or two columns of an article, a slide),
the font and its size, the resolution of a PNG and whether the title is
kept (a figure of an article has its caption instead). Everything can be
changed in the dialog before saving; the last choices are remembered.

"LaTeX look" uses Matplotlib's own Computer Modern fonts (no TeX
installation needed): the figure matches the text of a LaTeX document.

:func:`figure_rc` and :class:`ExportStyle` have no Qt (tested on their own);
:class:`ExportDialog` is the dialog.
"""

from __future__ import annotations

from ..i18n import N_, tr

from dataclasses import asdict, dataclass, replace

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
)

CM = 1 / 2.54
FORMATS = {"pdf": N_("PDF (vector, for LaTeX)"), "svg": N_("SVG (vector)"), "eps": N_("EPS (vector)"),
           "png": N_("PNG (image)")}
FONTS = {"sans": N_("Sans serif (Arial, like the screen)"), "latex": N_("LaTeX look (Computer Modern)"),
         "serif": N_("Serif (Times)")}


@dataclass(frozen=True)
class ExportStyle:
    width_cm: float = 17.8
    height_cm: float = 11.7
    font: str = "sans"                # key of FONTS
    font_pt: float = 9.5
    dpi: int = 150
    title: bool = True
    legend: bool = True
    keep_zoom: bool = True
    fmt: str = "png"                  # key of FORMATS

    @property
    def scale(self) -> float:
        """Font sizes of the page (9.5 pt) scaled to this one."""
        return self.font_pt / 9.5

    @property
    def size_scale(self) -> float:
        """Markers and lines: thinner on a narrow figure (one column), thicker on slides."""
        return min(1.4, max(0.55, (self.width_cm / 17.8) ** 0.6))


PRESETS: dict[str, ExportStyle] = {
    N_("Screen / report"): ExportStyle(),
    N_("Article — one column (8.6 cm)"): ExportStyle(8.6, 6.4, "latex", 8.0, 600, False, True, True, "pdf"),
    N_("Article — two columns (17.8 cm)"): ExportStyle(17.8, 8.9, "latex", 9.0, 600, False, True, True, "pdf"),
    N_("Thesis — page width (15 cm)"): ExportStyle(15.0, 9.3, "latex", 10.0, 300, False, True, True, "pdf"),
    N_("Slides — 16:9"): ExportStyle(24.0, 13.5, "sans", 16.0, 200, True, True, True, "png"),
}


def figure_rc(style: ExportStyle) -> dict:
    """Matplotlib rc parameters of the style (over the page's own)."""
    rc = {"font.size": style.font_pt, "savefig.dpi": style.dpi, "pdf.fonttype": 42, "ps.fonttype": 42,
          "svg.fonttype": "none"}
    if style.font == "latex":
        rc.update({"font.family": "serif", "font.serif": ["cmr10", "DejaVu Serif"],
                   "mathtext.fontset": "cm", "axes.formatter.use_mathtext": True})
    elif style.font == "serif":
        rc.update({"font.family": "serif", "font.serif": ["Times New Roman", "Times", "DejaVu Serif"],
                   "mathtext.fontset": "stix"})
    else:
        rc.update({"font.family": ["Arial", "DejaVu Sans"], "mathtext.fontset": "dejavusans"})
    return rc


_GREEK = {"Ω": r"\Omega", "Δ": r"\Delta", "φ": r"\varphi", "θ": r"\theta", "ζ": r"\zeta", "η": r"\eta",
          "ξ": r"\xi", "ω": r"\omega", "β": r"\beta", "ε": r"\varepsilon", "σ": r"\sigma", "γ": r"\gamma",
          "μ": r"\mu", "ν": r"\nu", "π": r"\pi", "α": r"\alpha", "δ": r"\delta", "λ": r"\lambda"}
_SYMBOLS = {"°": r"^\circ", "±": r"\pm", "×": r"\times", "·": r"\cdot", "≈": r"\approx", "−": "-",
            "%": r"\%", "→": r"\rightarrow", "≤": r"\leq", "≥": r"\geq"}
_SUB = dict(zip("₀₁₂₃₄₅₆₇₈₉", "0123456789"))
_HAT = "̂"


def latex_text(s: str) -> str:
    """A label of the page written for Matplotlib's Computer Modern (cmr10 has only ASCII):
    Greek letters, symbols, hats (X̂) and subscripts (f₁) become mathtext; dashes become '-'."""
    if not s or "$" in s:
        return s
    out, i = [], 0
    while i < len(s):
        c = s[i]
        nxt = s[i + 1] if i + 1 < len(s) else ""
        if nxt == _HAT:
            out.append("$\\hat{" + _GREEK.get(c, c) + "}$")
            i += 2
            continue
        if nxt in _SUB and (c.isascii() and c.isalpha() or c in _GREEK):
            out.append("$" + _GREEK.get(c, c) + "_{" + _SUB[nxt] + "}$")
            i += 2
            continue
        if c in _GREEK:
            out.append("$" + _GREEK[c] + "$")
        elif c in _SUB:
            out.append("$_{" + _SUB[c] + "}$")
        elif c in _SYMBOLS:
            out.append("$" + _SYMBOLS[c] + "$")
        elif c in "—–":
            out.append("-")
        elif ord(c) > 126:
            out.append("?")
        else:
            out.append(c)
        i += 1
    return "".join(out).replace("$$", "")


def apply_text_style(fig, style: ExportStyle) -> None:
    """After drawing: the texts of the figure in the font of the style (LaTeX look: mathtext)."""
    if style.font != "latex":
        return
    from matplotlib.text import Text
    for t in fig.findobj(Text):
        txt = t.get_text()
        if txt:
            t.set_text(latex_text(txt))


def _settings() -> QSettings:
    return QSettings()


def load_style() -> tuple[str, ExportStyle]:
    s = _settings()
    name = str(s.value("results/export_preset", "Screen / report"))
    base = PRESETS.get(name, PRESETS["Screen / report"])
    vals = {}
    for k, v in asdict(base).items():
        raw = s.value(f"results/export_{k}", None)
        if raw is None:
            continue
        try:
            vals[k] = (str(raw).lower() in ("true", "1")) if isinstance(v, bool) else type(v)(raw)
        except (TypeError, ValueError):
            pass
    if vals.get("font") not in FONTS:
        vals.pop("font", None)
    if vals.get("fmt") not in FORMATS:
        vals.pop("fmt", None)
    return name, replace(base, **vals)


def save_style(name: str, style: ExportStyle) -> None:
    s = _settings()
    s.setValue("results/export_preset", name)
    for k, v in asdict(style).items():
        s.setValue(f"results/export_{k}", v)


class ExportDialog(QDialog):
    """Size, font, resolution and format of the figure to save."""

    def __init__(self, parent=None, zoomed: bool = False):
        super().__init__(parent)
        self.setWindowTitle(tr("Save figure"))
        name, st = load_style()
        self.preset = QComboBox()
        for key in PRESETS:                                   # shown translated; the key is what is saved
            self.preset.addItem(tr(key), key)
        self.preset.addItem(tr("Custom"), "Custom")
        self.width = QDoubleSpinBox()
        self.height = QDoubleSpinBox()
        for w in (self.width, self.height):
            w.setRange(3.0, 60.0)
            w.setDecimals(1)
            w.setSingleStep(0.5)
            w.setSuffix(tr(" cm"))
        self.font = QComboBox()
        for k, v in FONTS.items():
            self.font.addItem(tr(v), k)
        self.font_pt = QDoubleSpinBox()
        self.font_pt.setRange(5.0, 32.0)
        self.font_pt.setDecimals(1)
        self.font_pt.setSuffix(tr(" pt"))
        self.dpi = QSpinBox()
        self.dpi.setRange(72, 1200)
        self.dpi.setSingleStep(50)
        self.dpi.setSuffix(tr(" dpi"))
        self.dpi.setToolTip(tr("Resolution of a PNG (vector formats do not need it)"))
        self.fmt = QComboBox()
        for k, v in FORMATS.items():
            self.fmt.addItem(tr(v), k)
        self.title = QCheckBox(tr("Title above the plot"))
        self.title.setToolTip(tr("Off for an article: the caption says what the figure is"))
        self.legend = QCheckBox(tr("Legend"))
        self.keep_zoom = QCheckBox(tr("Keep the current zoom"))
        self.keep_zoom.setEnabled(zoomed)
        if not zoomed:
            self.keep_zoom.setToolTip(tr("The plot is not zoomed"))

        form = QFormLayout()
        form.addRow(tr("Preset:"), self.preset)
        form.addRow(tr("Width:"), self.width)
        form.addRow(tr("Height:"), self.height)
        form.addRow(tr("Font:"), self.font)
        form.addRow(tr("Font size:"), self.font_pt)
        form.addRow(tr("Format:"), self.fmt)
        form.addRow(tr("Resolution:"), self.dpi)
        form.addRow("", self.title)
        form.addRow("", self.legend)
        form.addRow("", self.keep_zoom)
        note = QLabel(tr("Article presets: the sizes of the common journal columns, Computer Modern like the "
                      "LaTeX text, PDF with the text kept as text."))
        note.setObjectName("mutedText")
        note.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(note)
        lay.addWidget(buttons)

        self._applying = False
        self._set(st)
        self._select_preset(name if name in PRESETS and PRESETS[name] == st else "Custom")
        self.preset.currentIndexChanged.connect(lambda _i: self._preset_chosen(self.preset.currentData()))
        for w in (self.width, self.height, self.font_pt, self.dpi):
            w.valueChanged.connect(self._edited)
        for w in (self.font, self.fmt):
            w.currentIndexChanged.connect(self._edited)
        for w in (self.title, self.legend, self.keep_zoom):
            w.toggled.connect(self._edited)
        self._sync_dpi()

    def _set(self, st: ExportStyle):
        self._applying = True
        self.width.setValue(st.width_cm)
        self.height.setValue(st.height_cm)
        self.font.setCurrentIndex(max(0, self.font.findData(st.font)))
        self.font_pt.setValue(st.font_pt)
        self.dpi.setValue(st.dpi)
        self.fmt.setCurrentIndex(max(0, self.fmt.findData(st.fmt)))
        self.title.setChecked(st.title)
        self.legend.setChecked(st.legend)
        self.keep_zoom.setChecked(st.keep_zoom)
        self._applying = False
        self._sync_dpi()

    def _select_preset(self, key: str):
        self.preset.setCurrentIndex(max(0, self.preset.findData(key)))

    def _preset_chosen(self, name: str):
        if name in PRESETS:
            self._set(PRESETS[name])

    def _edited(self, *_):
        self._sync_dpi()
        if self._applying:
            return
        name = self.preset.currentData()
        if name in PRESETS and PRESETS[name] != self.style():
            self.preset.blockSignals(True)
            self._select_preset("Custom")
            self.preset.blockSignals(False)

    def _sync_dpi(self):
        self.dpi.setEnabled(self.fmt.currentData() == "png")

    def style(self) -> ExportStyle:
        return ExportStyle(self.width.value(), self.height.value(), self.font.currentData(), self.font_pt.value(),
                           self.dpi.value(), self.title.isChecked(), self.legend.isChecked(),
                           self.keep_zoom.isChecked(), self.fmt.currentData())

    def remember(self):
        save_style(self.preset.currentData(), self.style())
