"""Results page: interactive plots of the ``.dat`` files, with overlay.

Left: the loaded sets (result folders or single files; tick = shown) and,
for time series, the frequencies to show. Right: the plot, with a hover
read-out of the nearest point, optional error bars and peak markers.

Above the plot, the plot chooser: three buttons for the kind of plot
(response curves, time series, tables), the plots of that kind in a list,
and ◀ / ▶ to go through them. The display options (error bars, legend…) are
on the row under it, with *Show:*.

Sources: Add folder…, Add files…, drag and drop, "Show in Results" on the
Home page, and automatically the output folder of the Processing page after
every finished video.

Tables from elsewhere (``.dat``, ``.txt``, ``.csv``, ``.xlsx``: a paper,
MATLAB, a spreadsheet) are plotted together with the results: the dialog of
:mod:`slosh.gui.table_dialog` chooses their columns and the plot they go on.
*Export data…* writes the curves of the plot shown to ``.csv``, ``.xlsx`` or
``.dat`` (to plot them elsewhere, or to edit and load them back).

- A click on a point of a response curve opens that frequency: its time
  series, the hysteresis loop, the free surface η(x, t), the replay of the
  Processing page or the video itself (*← back* returns to the curve).
- *Free surface η(x, t)*: space-time plot of the profile (:mod:`.results_eta`).
- *Free surface profile η(x)*: the surface of one frame as a continuous curve from 0 to L.
- *Difference*: the curves of every set minus those of a reference set, in a
  panel under the plot, with mean, rms and max (:mod:`.results_compare`).
- *Save figure…*: size, font and format for a report, an article or slides
  (:mod:`.figure_export`).
"""

from __future__ import annotations

from ..i18n import tr

import warnings
from pathlib import Path

import matplotlib as mpl
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from PySide6.QtCore import QEvent, QPoint, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPalette, QPixmap, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSlider,
    QToolButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .results_data import (
    GROUP_BUTTONS,
    GROUP_NAMES,
    PALETTE,
    VIEW_BY_KEY,
    VIEWS,
    Curve,
    ResultSet,
    View,
    available_items,
    build_curves,
    find_peaks_auto,
    freq_label,
    is_result_file,
    load_file,
    load_table,
    scan_folder,
)
from .figure_export import CM, FORMATS, ExportDialog, ExportStyle, apply_text_style, figure_rc
from .results_compare import differences
from .results_eta import (color_limit, continuous_profile, has_eta, load_eta, position_fraction,
                          zeta_limit)
from .tables import TABLE_EXT, TableError, write_table

TABLE_FILTER = (tr("Data and tables (*.dat *.txt *.csv *.xlsx *.xlsm);;Result files (*.dat);;"
                "Excel (*.xlsx *.xlsm);;CSV (*.csv);;All files (*)"))

HOVER_RADIUS_PX = 25
FONT = {"font.family": ["Arial", "DejaVu Sans"], "font.size": 9.5,
        "xtick.direction": "in", "ytick.direction": "in", "xtick.top": True, "ytick.right": True,
        "axes.unicode_minus": False}
LIGHT = {"fig": "#ffffff", "ax": "#ffffff", "text": "#262626", "grid": (0.15, 0.15, 0.15, 0.15)}


def _same(a: Path, b: Path) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return False


class _Toolbar(NavigationToolbar2QT):
    # only navigation: saving is done by "Save figure…" (always white background)
    toolitems = [t for t in NavigationToolbar2QT.toolitems if t[0] in ("Home", "Back", "Forward", None, "Pan", "Zoom")]


# =========================================================================
class HoverTool:
    """Read-out of the nearest data point, drawn with blitting (no full redraw)."""

    def __init__(self, canvas: FigureCanvasQTAgg, toolbar, on_text):
        self.canvas, self.toolbar, self.on_text = canvas, toolbar, on_text
        self.ax = None
        self.series: list[dict] = []
        self._disp = None
        self._bg = None
        self.marker = self.annot = None
        canvas.mpl_connect("draw_event", self._on_draw)
        canvas.mpl_connect("motion_notify_event", self._on_move)
        canvas.mpl_connect("figure_leave_event", lambda _e: self._hide())

    def attach(self, ax, series: list[dict], colors: dict):
        self.ax, self.series, self._disp, self.image = ax, series, None, None
        self.marker, = ax.plot([], [], "o", ms=10, mfc="none", mec=colors["text"], mew=1.6,
                               animated=True, zorder=10)
        self.annot = ax.annotate(
            "", xy=(0, 0), xytext=(14, 14), textcoords="offset points", fontsize=8.5, animated=True,
            color=colors["text"], zorder=11,
            bbox=dict(boxstyle="round,pad=0.4", fc=colors["ax"], ec=colors["text"], lw=0.6, alpha=0.95))

    def attach_image(self, ax, field, colors: dict):
        """Read-out of the space-time plot of η: the sample under the mouse."""
        self.attach(ax, [], colors)
        self.image = field

    def nearest(self, ev):
        """(series, index) of the data point nearest to a mouse event, within the radius."""
        if self.ax is None or ev.inaxes is not self.ax or not self.series:
            return None
        best = (np.inf, None, None)
        for si, d in enumerate(self._points()):
            if self.series[si]["kind"] != "data":
                continue
            with np.errstate(invalid="ignore"):
                r2 = (d[:, 0] - ev.x) ** 2 + (d[:, 1] - ev.y) ** 2
            if not np.isfinite(r2).any():
                continue
            i = int(np.nanargmin(r2))
            if r2[i] < best[0]:
                best = (r2[i], si, i)
        if best[1] is None or best[0] > HOVER_RADIUS_PX ** 2:
            return None
        return self.series[best[1]], best[2]

    def _on_draw(self, _ev):
        self._bg = self.canvas.copy_from_bbox(self.canvas.figure.bbox)
        self._disp = None            # zoom/pan/resize: display coordinates changed

    def _hide(self):
        if self._bg is not None and self.marker is not None and self.marker.get_visible():
            self.marker.set_visible(False)
            self.annot.set_visible(False)
            self.canvas.restore_region(self._bg)
            self.canvas.blit(self.canvas.figure.bbox)

    def _points(self):
        if self._disp is None:
            t = self.ax.transData
            self._disp = [t.transform(np.column_stack([s["x"], s["y"]])) for s in self.series]
        return self._disp

    def _on_move(self, ev):
        if getattr(self, "image", None) is not None:
            self._on_move_image(ev)
            return
        if (self.ax is None or ev.inaxes is not self.ax or self._bg is None or not self.series
                or str(getattr(self.toolbar, "mode", ""))):
            self._hide()
            return
        best = (np.inf, None, None)
        for si, d in enumerate(self._points()):
            with np.errstate(invalid="ignore"):
                r2 = (d[:, 0] - ev.x) ** 2 + (d[:, 1] - ev.y) ** 2
            if not np.isfinite(r2).any():
                continue
            i = int(np.nanargmin(r2))
            # peaks win over the line they sit on
            score = r2[i] - (30.0 if self.series[si]["kind"] != "data" else 0.0)
            if score < best[0]:
                best = (score, si, i)
        _, si, i = best
        if si is None or best[0] > HOVER_RADIUS_PX ** 2:
            self._hide()
            return
        s = self.series[si]
        x, y = s["x"][i], s["y"][i]
        text, line = s["fmt"](s, i)
        self.marker.set_data([x], [y])
        self.marker.set_visible(True)
        self.annot.xy = (x, y)
        self.annot.set_text(text)
        # keep the box inside the axes: flip to the left/below near the edges
        x0, x1 = self.ax.bbox.x0, self.ax.bbox.x1
        y0, y1 = self.ax.bbox.y0, self.ax.bbox.y1
        px, py = self._points()[si][i]
        dx = -14 if px > x0 + 0.6 * (x1 - x0) else 14
        dy = -14 if py > y0 + 0.7 * (y1 - y0) else 14
        self.annot.set_position((dx, dy))
        self.annot.set_ha("right" if dx < 0 else "left")
        self.annot.set_va("top" if dy < 0 else "bottom")
        self.annot.set_visible(True)
        self.canvas.restore_region(self._bg)
        self.ax.draw_artist(self.marker)
        self.ax.draw_artist(self.annot)
        self.canvas.blit(self.canvas.figure.bbox)
        self.on_text(line)

    def _on_move_image(self, ev):
        f = self.image
        hit = (f.value_at(ev.xdata, ev.ydata) if ev.inaxes is self.ax and ev.xdata is not None
               and not str(getattr(self.toolbar, "mode", "")) else None)
        if hit is None or self._bg is None:
            self._hide()
            return
        i, j, z = hit
        xs = tr("ξ = {xi:.1f} mm").format(xi=f.xi[j]) if f.xi_mm else f"ξ/w = {f.xi[j]:.3f}"
        ts = f"t = {f.t[i]:.3f} s" if f.t_s else tr("frame {t:.0f}").format(t=f.t[i])
        zs = tr("ζ = {z:+.2f} mm  (η = {v:.2f} mm)").format(z=z, v=z + f.h_mm) if np.isfinite(z) else tr("ζ = — (not detected)")
        self.marker.set_data([f.xi[j]], [f.t[i]])
        self.marker.set_visible(True)
        self.annot.xy = (f.xi[j], f.t[i])
        self.annot.set_text(f"{xs}\n{ts}\n{zs}")
        self.annot.set_visible(True)
        self.canvas.restore_region(self._bg)
        self.ax.draw_artist(self.marker)
        self.ax.draw_artist(self.annot)
        self.canvas.blit(self.canvas.figure.bbox)
        self.on_text("  ·  ".join((xs, ts, zs, f.source.name)))


# =========================================================================
class ResultsPage(QWidget):
    message = Signal(str)
    replay_requested = Signal(object, str)     # result folder, frequency: the replay of the Processing page

    # point of a response curve -> what it opens (view key, menu text)
    POINT_VIEWS = (("s_cm_x", tr("CM X time series")), ("s_cm_y", tr("CM Y time series")), ("s_tank", tr("Tank motion")),
                   ("s_hysteresis", tr("Hysteresis loop (CM × tank)")), ("s_eta", tr("Free surface η(x, t)")),
                   ("s_eta_profile", tr("Free surface profile η(x)")))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sets: list[ResultSet] = []
        # set by the main window: (folder, freq) -> index of a replay of the Processing page / the video file
        self.replay_lookup = None
        self.video_lookup = None
        self._back_view: str | None = None     # response curve to go back to after a click on a point
        self.diffs: list = []                  # differences of the plot shown (Difference mode)
        self._selected: dict[str, list[str]] = {"series": [], "other": []}   # chosen items per group
        self._filling = False
        self._dirty = False
        self.last_dir: Path | None = None
        self.peak_stats: list[str] = []
        self._prof: dict | None = None         # the η(x) profile drawn (to move its instant quickly)

        split = QSplitter(Qt.Horizontal)
        split.addWidget(self._build_left())
        split.addWidget(self._build_plot())
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([300, 900])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 8)
        lay.addWidget(split)
        self.setAcceptDrops(True)
        self._fill_set_list()
        self._fill_views()
        self._refresh_items()
        self.redraw()

    # ================================================================ layout
    def _build_left(self) -> QWidget:
        title = QLabel(tr("Data"))
        title.setObjectName("section")
        self.add_folder_button = QPushButton(tr("Add folder…"))
        self.add_folder_button.setToolTip(tr("A result folder (slosh or MATLAB names). A folder without .dat "
                                          "files adds each of its sub-folders that has some."))
        self.add_folder_button.clicked.connect(self._choose_folder)
        self.add_files_button = QPushButton(tr("Add files…"))
        self.add_files_button.setToolTip(tr("Result files (.dat), or tables from elsewhere — .dat, .txt, .csv, "
                                          ".xlsx (a paper,\nMATLAB, a spreadsheet) — to plot together with "
                                          "the results. Each file is its own entry."))
        self.add_files_button.clicked.connect(self._choose_files)
        self.remove_button = QPushButton(tr("Remove"))
        self.remove_button.clicked.connect(self.remove_selected)
        self.clear_button = QPushButton(tr("Clear all"))
        self.clear_button.clicked.connect(self.clear)
        self.reload_button = QPushButton(tr("Reload"))
        self.reload_button.setToolTip(tr("Read the files again (e.g. after a new processing)"))
        self.reload_button.clicked.connect(self.reload_all)
        r1 = QHBoxLayout()
        r1.addWidget(self.add_folder_button)
        r1.addWidget(self.add_files_button)
        r2 = QHBoxLayout()
        r2.addWidget(self.remove_button)
        r2.addWidget(self.clear_button)
        r2.addWidget(self.reload_button)

        self.set_list = QListWidget()
        self.set_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.set_list.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.set_list.setTextElideMode(Qt.ElideMiddle)
        self.set_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.set_list.customContextMenuRequested.connect(self._set_menu)
        self.set_list.itemChanged.connect(self._set_changed)
        hint = QLabel(tr("Tick = shown · double-click = rename · right-click = colour, columns of a table.\n"
                      "You can also drop folders or .dat, .csv, .xlsx files here."))
        hint.setObjectName("mutedText")
        hint.setWordWrap(True)

        self.items_title = QLabel(tr("Frequencies"))
        self.items_title.setObjectName("section")
        self.items_all = QPushButton(tr("All"))
        self.items_all.clicked.connect(lambda: self._check_items(True))
        self.items_none = QPushButton(tr("None"))
        self.items_none.clicked.connect(lambda: self._check_items(False))
        ih = QHBoxLayout()
        ih.addWidget(self.items_title)
        ih.addStretch(1)
        ih.addWidget(self.items_all)
        ih.addWidget(self.items_none)
        self.item_list = QListWidget()
        self.item_list.setTextElideMode(Qt.ElideMiddle)
        self.item_list.itemChanged.connect(self._item_changed)
        self.items_box = QWidget()
        ib = QVBoxLayout(self.items_box)
        ib.setContentsMargins(0, 6, 0, 0)
        ib.addLayout(ih)
        ib.addWidget(self.item_list, 1)

        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(title)
        v.addLayout(r1)
        v.addLayout(r2)
        v.addWidget(self.set_list, 2)
        v.addWidget(hint)
        v.addWidget(self.items_box, 3)
        w.setMinimumWidth(240)
        return w

    def _build_plot(self) -> QWidget:
        # ---- the plot chooser: kind of plot (buttons), then the plot itself (list, ◀ ▶)
        self.view_box = QComboBox()
        self.view_box.setObjectName("plotBox")
        self.view_box.setMinimumWidth(220)
        self.view_box.setMaximumWidth(520)
        self.view_box.setMaxVisibleItems(24)
        self.view_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.view_box.setMinimumContentsLength(24)
        self.view_box.setToolTip(tr("The plot shown: choose another one here"))
        self.view_box.currentIndexChanged.connect(self._view_changed)
        self._group = VIEWS[0].group                  # kind of plot whose plots are in view_box
        self._last_in_group: dict[str, str] = {}      # the plot last shown of each kind
        self.group_buttons: dict[str, QPushButton] = {}
        for g in dict.fromkeys(v.group for v in VIEWS):
            b = QPushButton(GROUP_BUTTONS[g])
            b.setObjectName("plotGroup")
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setToolTip(GROUP_NAMES[g])
            b.clicked.connect(lambda _on, g=g: self._choose_group(g))
            self.group_buttons[g] = b
        self.prev_button, self.next_button = QToolButton(), QToolButton()
        for b, text, tip, step in ((self.prev_button, "◀", tr("Previous plot"), -1),
                                   (self.next_button, "▶", tr("Next plot"), 1)):
            b.setText(text)
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.clicked.connect(lambda _on=False, step=step: self.step_view(step))
        self.errors_box = QCheckBox(tr("Error bars"))
        self.errors_box.setChecked(True)
        self.peaks_box = QCheckBox(tr("Peaks"))
        self.peaks_box.setToolTip(tr("Mark one maximum and one minimum per cycle (time series)\n"
                                  "and show their mean and spread below the plot."))
        self.align_box = QCheckBox(tr("Align start"))
        self.align_box.setToolTip(tr("Time series: start every curve at t = 0 (the steady windows of\n"
                                  "different frequencies are at different times in the videos)"))
        self.legend_box = QCheckBox(tr("Legend"))
        self.legend_box.setChecked(True)
        self.diff_box = QCheckBox(tr("Difference to"))
        self.diff_box.setToolTip(tr("A panel under the plot with every curve minus the same curve of the reference\n"
                                 "set (same frequency, same sub-curve), with its mean, rms and maximum. The\n"
                                 "reference is interpolated at the x of the other curve, never extrapolated."))
        self.ref_box = QComboBox()
        self.ref_box.setToolTip(tr("The reference set of the difference"))
        self.ref_box.setMinimumWidth(120)
        self.ref_box.currentIndexChanged.connect(lambda _i: self.diff_box.isChecked() and self.redraw())
        for c in (self.errors_box, self.peaks_box, self.align_box, self.legend_box, self.diff_box):
            c.toggled.connect(lambda _on: self.redraw())
        self.back_button = QPushButton(tr("← back"))
        self.back_button.setToolTip(tr("Back to the response curve"))
        self.back_button.clicked.connect(self.go_back)
        self.back_button.hide()

        self.figure = Figure(figsize=(8, 5), dpi=100)
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.canvas.setMinimumSize(300, 220)
        self.toolbar = _Toolbar(self.canvas, self)
        self.toolbar.setIconSize(self.toolbar.iconSize() * 0.85)
        self.save_button = QPushButton(tr("Save figure…"))
        self.save_button.setToolTip(tr("PDF, SVG, EPS or PNG with a white background: presets for a report, an\n"
                                    "article (one or two columns, LaTeX fonts) or slides"))
        self.save_button.clicked.connect(self._save_figure)
        self.export_button = QPushButton(tr("Export data…"))
        self.export_button.setToolTip(tr("The curves of this plot as columns (x, y, error of each) in .csv, .xlsx "
                                      "or .dat:\nto plot them in another program, or to edit them and load them "
                                      "back here (Add files…)"))
        self.export_button.clicked.connect(self._export_data)
        self.hover = HoverTool(self.canvas, self.toolbar, self._set_readout)
        self.canvas.mpl_connect("button_press_event", self._on_click)

        chooser = QFrame()
        chooser.setObjectName("plotChooser")
        bar = QHBoxLayout(chooser)
        bar.setContentsMargins(8, 5, 8, 5)
        title = QLabel(tr("What to plot"))
        title.setObjectName("section")
        bar.addWidget(self.back_button)
        bar.addWidget(title)
        for b in self.group_buttons.values():
            bar.addWidget(b)
        bar.addSpacing(10)
        bar.addWidget(self.prev_button)
        bar.addWidget(self.view_box, 1)
        bar.addWidget(self.next_button)
        bar.addStretch(1)
        self.chooser = chooser
        options = QHBoxLayout()
        options.addWidget(QLabel(tr("Show:")))
        options.addWidget(self.errors_box)
        options.addWidget(self.peaks_box)
        options.addWidget(self.align_box)
        options.addWidget(self.legend_box)
        options.addWidget(self.diff_box)
        options.addWidget(self.ref_box)
        options.addStretch(1)
        # η(x) at one instant: which frame, and the detected samples under the curve
        self.instant_slider = QSlider(Qt.Horizontal)
        self.instant_slider.setRange(0, 0)
        self.instant_slider.setToolTip(tr("Instant of the profile (← / → one frame, Page Up / Down ten)"))
        self.instant_slider.setPageStep(10)
        self.instant_slider.valueChanged.connect(self._instant_changed)
        self.instant_label = QLabel(" ")
        self.instant_label.setMinimumWidth(190)
        self.points_box = QCheckBox(tr("Detected points"))
        self.points_box.setToolTip(tr("The samples of the detection under the curve: one per pixel column,\n"
                                   "heights in whole pixels (steps). The curve goes through the centre\n"
                                   "of each step."))
        self.points_box.toggled.connect(lambda _on: self.redraw())
        self.instant_row = QWidget()
        ir = QHBoxLayout(self.instant_row)
        ir.setContentsMargins(0, 0, 0, 0)
        ir.addWidget(QLabel(tr("Instant:")))
        ir.addWidget(self.instant_slider, 1)
        ir.addWidget(self.instant_label)
        ir.addWidget(self.points_box)
        self.instant_row.hide()
        bar2 = QHBoxLayout()
        bar2.addLayout(options, 1)
        bar2.addWidget(self.toolbar)
        bar2.addWidget(self.export_button)
        bar2.addWidget(self.save_button)

        info = QFrame()
        info.setObjectName("infoBox")
        il = QVBoxLayout(info)
        il.setContentsMargins(10, 6, 10, 6)
        self.readout = QLabel()
        self.readout.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.readout.setWordWrap(True)
        self.stats_label = QLabel()
        self.stats_label.setObjectName("mutedText")
        self.stats_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.stats_label.setWordWrap(True)
        il.addWidget(self.readout)
        il.addWidget(self.stats_label)

        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(chooser)
        v.addLayout(bar2)
        v.addWidget(self.instant_row)
        v.addWidget(self.canvas, 1)
        v.addWidget(info)
        return w

    # ================================================================ sets
    def _next_color(self) -> str:
        used = {s.color for s in self.sets}
        free = [c for c in PALETTE if c not in used]
        return free[0] if free else PALETTE[len(self.sets) % len(PALETTE)]

    def _add_set(self, rs: ResultSet) -> ResultSet:
        rs.color = self._next_color()
        self.sets.append(rs)
        return rs

    def find_set(self, source: Path) -> ResultSet | None:
        return next((s for s in self.sets if _same(s.source, source)), None)

    def add_folder(self, folder, label: str | None = None, quiet: bool = False) -> list[ResultSet]:
        """Adds a result folder (or each sub-folder with .dat files when it has none)."""
        folder = Path(folder)
        self.last_dir = folder
        candidates = [folder]
        if not any(folder.glob("*.dat")):
            candidates = sorted(p for p in folder.iterdir() if p.is_dir() and any(p.glob("*.dat")))
        added = []
        for f in candidates:
            if self.find_set(f) is not None:
                continue
            added.append(self._add_set(scan_folder(f, label if f == folder else None)))
        if not candidates and not quiet:
            self.message.emit(tr("No .dat files in {folder} or in its sub-folders.").format(folder=folder))
        elif added:
            self.message.emit(tr("Loaded: ") + ", ".join(f"{s.label} ({s.summary()})" for s in added))
        self._sets_changed(new=added)
        return added

    def add_files(self, files, ask: bool = False) -> list[ResultSet]:
        """Result files by their names; any other table (.dat, .txt, .csv, .xlsx) as a
        table from elsewhere. ``ask``: one table added → the dialog of its columns."""
        added, tables, problems = [], [], []
        for p in map(Path, files):
            if not p.is_file():
                problems.append(tr("{name}: not found").format(name=p.name))
                continue
            if p.suffix.lower() not in TABLE_EXT + (".xls",):
                problems.append(tr("{name}: not a .dat, .txt, .csv or .xlsx file").format(name=p.name))
                continue
            self.last_dir = p.parent
            if self.find_set(p) is not None:
                continue
            if is_result_file(p):
                added.append(self._add_set(load_file(p)))
                continue
            try:
                rs = load_table(p)
            except (TableError, OSError) as e:
                problems.append(str(e))
                continue
            except Exception as e:  # noqa: BLE001 — a broken file must not stop the others
                problems.append(f"{p.name}: {type(e).__name__}: {e}")
                continue
            added.append(self._add_set(rs))
            tables.append(rs)
        if problems:
            self.message.emit(tr("Not loaded: ") + "; ".join(problems))
        elif tables and not (ask and len(tables) == 1):
            self.message.emit(tr("Loaded: ") + ", ".join(f"{s.label} ({s.summary()})" for s in tables))
        self._sets_changed(new=added)
        if ask and len(tables) == 1:
            self.open_table_dialog(tables[0], new=True)
        return added

    def add_path(self, path, ask: bool = False):
        """Folder or file (Home page, drag and drop)."""
        p = Path(path)
        return self.add_folder(p) if p.is_dir() else self.add_files([p], ask=ask)

    # ---------------------------------------------------------------- tables from elsewhere
    def open_table_dialog(self, rs: ResultSet, new: bool = False) -> bool:
        """Columns of a table and the plot they go on. True when accepted."""
        from .table_dialog import TableDialog
        dlg = TableDialog(rs, self.current_view().key, self, apply=lambda plots: self._apply_plots(rs, plots),
                          new=new)
        if not self._exec_table_dialog(dlg):
            return False
        self._apply_plots(rs, rs.plots)
        self.message.emit(f"{rs.label}: {rs.summary()}")
        return True

    @staticmethod
    def _exec_table_dialog(dlg) -> int:
        return dlg.exec()                     # replaced in the tests

    def _apply_plots(self, rs: ResultSet, plots):
        """New curves of a table: drawn, on its plot if the page shows another one."""
        rs.plots = plots
        self._fill_set_list()
        self._fill_views()
        targets = rs.table_targets()
        if targets and self.current_view().key not in targets:
            self._select_view(next(v.key for v in VIEWS if v.key in targets))
        self._refresh_items()
        self.redraw()

    def reload_folder(self, folder, label: str | None = None, freq: str | None = None):
        """Called by the Processing page after each finished video."""
        folder = Path(folder)
        rs = self.find_set(folder)
        if rs is None:
            self.add_folder(folder, label, quiet=True)
        else:
            new = scan_folder(folder, rs.label)
            rs.response, rs.series, rs.other = new.response, new.series, new.other
            self._sets_changed()
        if freq and not self._selected["series"]:
            self._selected["series"] = [freq]
            self._refresh_items()
        if self.isVisible():
            self.redraw()
        else:
            self._dirty = True

    def reload_all(self):
        for rs in self.sets:
            if rs.is_folder:
                new = scan_folder(rs.source, rs.label)
                rs.response, rs.series, rs.other = new.response, new.series, new.other
        self._sets_changed()

    def remove_selected(self):
        rows = sorted({self.set_list.row(i) for i in self.set_list.selectedItems()}, reverse=True)
        if not rows and self.set_list.currentRow() >= 0:
            rows = [self.set_list.currentRow()]
        for r in rows:
            del self.sets[r]
        self._sets_changed()

    def clear(self):
        self.sets.clear()
        self._selected = {"series": [], "other": []}
        self._sets_changed()

    def _sets_changed(self, new: list[ResultSet] | None = None):
        self._fill_set_list()
        self._fill_views()
        if new:
            self._choose_view_for(new)
        self._refresh_items()
        self.redraw()

    def _fill_set_list(self):
        self._filling = True
        self.set_list.clear()
        for rs in self.sets:
            it = QListWidgetItem(rs.label)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEditable)
            it.setCheckState(Qt.Checked if rs.visible else Qt.Unchecked)
            pix = QPixmap(14, 14)
            pix.fill(QColor(rs.color))
            it.setIcon(QIcon(pix))
            it.setToolTip(f"{rs.source}\n{rs.summary()}")
            self.set_list.addItem(it)
        self._filling = False
        self._fill_ref_box()
        has = bool(self.sets)
        self.remove_button.setEnabled(has)
        self.clear_button.setEnabled(has)
        self.reload_button.setEnabled(has)
        self.save_button.setEnabled(has)
        self.export_button.setEnabled(has)

    def _set_changed(self, it: QListWidgetItem):
        if self._filling:
            return
        rs = self.sets[self.set_list.row(it)]
        label = it.text().strip() or rs.label
        visible = it.checkState() == Qt.Checked
        if (label, visible) == (rs.label, rs.visible):
            return
        rs.label, rs.visible = label, visible
        self._fill_ref_box()
        self._fill_views()
        self._refresh_items()
        self.redraw()

    def _set_menu(self, pos):
        it = self.set_list.itemAt(pos)
        if it is None:
            return
        rs = self.sets[self.set_list.row(it)]
        m = QMenu(self)
        a_table = m.addAction(tr("Columns and plot…")) if rs.is_table else None
        a_color = m.addAction(tr("Change colour…"))
        a_rename = m.addAction(tr("Rename"))
        a_open = m.addAction(tr("Show in file explorer"))
        m.addSeparator()
        a_remove = m.addAction(tr("Remove"))
        a = m.exec(self.set_list.mapToGlobal(pos))
        if a is not None and a is a_table:
            self.open_table_dialog(rs)
        elif a is a_color:
            c = QColorDialog.getColor(QColor(rs.color), self, tr("Colour of {label}").format(label=rs.label))
            if c.isValid():
                rs.color = c.name()
                self._sets_changed()
        elif a is a_rename:
            self.set_list.editItem(it)
        elif a is a_open:
            target = rs.source if rs.is_folder else rs.source.parent
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        elif a is a_remove:
            self.sets.remove(rs)
            self._sets_changed()

    # ---------------------------------------------------------------- dialogs / drops
    def _choose_folder(self):
        p = QFileDialog.getExistingDirectory(self, tr("Add a result folder"), str(self.last_dir or Path.home()))
        if p:
            self.add_folder(p)

    def _choose_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, tr("Add files"), str(self.last_dir or Path.home()), TABLE_FILTER)
        if files:
            self.add_files(files, ask=True)

    def dragEnterEvent(self, ev):  # noqa: N802 (Qt API)
        if ev.mimeData().hasUrls() and any(u.isLocalFile() for u in ev.mimeData().urls()):
            ev.acceptProposedAction()

    def dropEvent(self, ev):  # noqa: N802
        paths = [Path(u.toLocalFile()) for u in ev.mimeData().urls() if u.isLocalFile()]
        for p in (q for q in paths if q.is_dir()):
            self.add_folder(p)
        files = [q for q in paths if q.is_file()]
        if files:
            self.add_files(files, ask=True)
        ev.acceptProposedAction()

    # ================================================================ views
    def current_view(self) -> View:
        key = self.view_box.currentData()
        return VIEW_BY_KEY.get(key, VIEWS[0])

    def _has_data(self, v: View) -> bool:
        """Some shown set has this plot (True when nothing is loaded: every plot is offered)."""
        visible = [s for s in self.sets if s.visible]
        return not visible or any(s.has_view(v) for s in visible)

    def _fill_views(self):
        """The plots of the current kind in the list, and which kinds have data."""
        current = self.view_box.currentData() or VIEWS[0].key
        self._fill_group(VIEW_BY_KEY.get(current, VIEWS[0]).group, current)

    def _fill_group(self, group: str, key: str | None):
        self._group = group
        model = QStandardItemModel()
        for v in VIEWS:
            if v.group != group:
                continue
            it = QStandardItem(v.title)
            it.setData(v.key, Qt.UserRole)
            if not self._has_data(v):
                it.setFlags(it.flags() & ~Qt.ItemIsEnabled)
                it.setToolTip(tr("No loaded data for this plot"))
            model.appendRow(it)
        self.view_box.blockSignals(True)
        self.view_box.setModel(model)
        i = self.view_box.findData(key) if key else -1
        self.view_box.setCurrentIndex(max(i, 0))
        self.view_box.blockSignals(False)
        for g, b in self.group_buttons.items():
            b.setChecked(g == group)
            has = any(self._has_data(v) for v in VIEWS if v.group == g)
            b.setEnabled(has or g == group)
            b.setToolTip(GROUP_NAMES[g] if has else GROUP_NAMES[g] + "\n" + tr("No loaded data for this plot"))
        self._update_steps()

    def _update_steps(self):
        keys = self._enabled_keys()
        cur = self.view_box.currentData()
        i = keys.index(cur) if cur in keys else -1
        self.prev_button.setEnabled(i > 0)
        self.next_button.setEnabled(0 <= i < len(keys) - 1)

    def _enabled_keys(self) -> list[str]:
        """The plots of the list that can be chosen, in order."""
        m = self.view_box.model()
        return [self.view_box.itemData(i) for i in range(self.view_box.count())
                if m.item(i) is not None and m.item(i).isEnabled()]

    def step_view(self, step: int):
        """◀ / ▶: the previous / next plot of this kind that has data."""
        keys = self._enabled_keys()
        cur = self.view_box.currentData()
        if cur in keys and 0 <= keys.index(cur) + step < len(keys):
            self._select_view(keys[keys.index(cur) + step])

    def _choose_group(self, group: str):
        """A kind of plot was clicked: its plot last shown, or the first one with data."""
        if group == self._group:
            self.group_buttons[group].setChecked(True)
            return
        plots = [v for v in VIEWS if v.group == group]
        last = self._last_in_group.get(group)
        target = next((v.key for v in plots if v.key == last and self._has_data(v)), None) \
            or next((v.key for v in plots if self._has_data(v)), plots[0].key)
        self._select_view(target)

    def _select_view(self, key: str):
        v = VIEW_BY_KEY.get(key)
        if v is None:
            return
        if v.group != self._group:                    # another kind: its plots in the list
            before = self.view_box.currentData()
            self._fill_group(v.group, key)
            if self.view_box.currentData() != before:
                self._view_changed(self.view_box.currentIndex())
            return
        i = self.view_box.findData(key)
        if i >= 0:
            self.view_box.setCurrentIndex(i)

    def select_view(self, key: str):
        self._select_view(key)

    def _choose_view_for(self, new: list[ResultSet]):
        """After loading: keep the current plot if the new data has it,
        otherwise go to the first plot the new data offers. Tables added to results
        keep the plot shown: they are usually there to be compared with it."""
        if all(s.is_table for s in new) and any(not s.is_table for s in self.sets):
            return
        v = self.current_view()
        if any(s.has_view(v) for s in new):
            return
        for v in VIEWS:
            if any(s.has_view(v) for s in new):
                self._select_view(v.key)
                return

    def _view_changed(self, _i):
        v = self.current_view()
        self._last_in_group[v.group] = v.key
        self._update_steps()
        if self._back_view is not None and self.current_view().key == self._back_view:
            self._back_view = None
            self.back_button.hide()
        self._refresh_items()
        self.redraw()

    # ---------------------------------------------------------------- items (frequencies / files)
    def _refresh_items(self):
        view = self.current_view()
        self.items_box.setVisible(view.group != "response")
        self.errors_box.setVisible(view.group == "response" or (view.group == "other" and any(
            s.is_table and s.visible for s in self.sets)))
        self.peaks_box.setVisible(view.group == "series" and view.kind not in ("hysteresis", "eta"))
        self.align_box.setVisible(view.group == "series" and view.kind not in ("hysteresis", "eta"))
        self.legend_box.setVisible(view.kind != "eta")
        self.instant_row.setVisible(view.key == "s_eta_profile")
        can = self._can_compare()
        self.diff_box.setVisible(can)
        self.ref_box.setVisible(can)
        if view.group == "response":
            return
        self.items_title.setText(tr("Frequencies") if view.group == "series" else tr("Files"))
        avail = available_items(view, self.sets)
        if view.group == "other" and not avail:
            self.items_box.setVisible(False)          # only tables: they are always drawn
        sel = [x for x in self._selected[view.group] if x in avail]
        if not sel and avail:
            sel = [avail[0]]
        self._selected[view.group] = sel + [x for x in self._selected[view.group] if x not in avail]
        self._filling = True
        self.item_list.clear()
        for x in avail:
            it = QListWidgetItem(f"{freq_label(x)}   ({x})" if view.group == "series" else x)
            it.setData(Qt.UserRole, x)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if x in sel else Qt.Unchecked)
            self.item_list.addItem(it)
        self._filling = False

    def _item_changed(self, _it):
        if self._filling:
            return
        group = self.current_view().group
        shown = {self.item_list.item(i).data(Qt.UserRole) for i in range(self.item_list.count())}
        checked = [self.item_list.item(i).data(Qt.UserRole) for i in range(self.item_list.count())
                   if self.item_list.item(i).checkState() == Qt.Checked]
        self._selected[group] = checked + [x for x in self._selected[group] if x not in shown]
        self.redraw()

    def _check_items(self, on: bool):
        self._filling = True
        for i in range(self.item_list.count()):
            self.item_list.item(i).setCheckState(Qt.Checked if on else Qt.Unchecked)
        self._filling = False
        self._item_changed(None)

    def selected_items(self) -> list[str]:
        g = self.current_view().group
        return [] if g == "response" else list(self._selected[g])

    # ================================================================ drawing
    def showEvent(self, ev):  # noqa: N802
        if self._dirty:
            self.redraw()
        super().showEvent(ev)

    def changeEvent(self, ev):  # noqa: N802
        if ev.type() == QEvent.PaletteChange and hasattr(self, "canvas"):
            self.redraw()
        super().changeEvent(ev)

    def _theme_colors(self) -> dict:
        pal = self.palette()
        text = pal.color(QPalette.WindowText)
        return {"fig": pal.color(QPalette.Window).name(), "ax": pal.color(QPalette.Base).name(),
                "text": text.name(), "grid": (text.redF(), text.greenF(), text.blueF(), 0.15)}

    def redraw(self):
        self._dirty = False
        self.hover.ax = None
        self.hover.image = None
        self.peak_stats = []
        series = self._draw(self.figure, self._theme_colors())
        self.canvas.draw()          # the hover background is captured here (draw_event)
        if isinstance(series, dict):
            self.hover.attach_image(series["ax"], series["image"], self._theme_colors())
        elif series:
            self.hover.attach(self.figure.axes[0], series, self._theme_colors())
        self.stats_label.setText("\n".join(self.peak_stats))
        self.stats_label.setVisible(bool(self.peak_stats))
        self._set_readout("")

    def _draw(self, fig: Figure, colors: dict, style: ExportStyle | None = None):
        """Draws the current view on ``fig``. Returns the hover data (None = empty plot; a dict
        for the image of η). ``style``: a figure being saved (fonts, title, legend)."""
        rc = dict(FONT)
        if style is not None:
            rc.update(figure_rc(style))
        with mpl.rc_context(rc):
            return self._draw_inner(fig, colors, style)

    @staticmethod
    def _style_axes(ax, colors: dict, grid: bool = True):
        ax.set_facecolor(colors["ax"])
        for sp in ax.spines.values():
            sp.set_color(colors["text"])
            sp.set_linewidth(0.6)
        ax.tick_params(colors=colors["text"], which="both", direction="in", top=True, right=True)
        if grid:
            ax.grid(True, color=colors["grid"][:3], alpha=colors["grid"][3], lw=0.6)

    def _draw_inner(self, fig: Figure, colors: dict, style: ExportStyle | None = None):
        view = self.current_view()
        k = style.scale if style is not None else 1.0          # font sizes of a figure being saved
        g = self._g = style.size_scale if style is not None else 1.0   # markers and lines of a small figure
        show_title = style is None or style.title
        show_legend = self.legend_box.isChecked() and (style is None or style.legend)
        self.diffs = []
        fig.clear()
        fig.set_facecolor(colors["fig"])
        if style is None:
            self._prof = None
        if view.key == "s_eta_profile":
            return self._draw_eta_profile(fig, colors, k, show_title, style is not None)
        if view.kind == "eta":
            return self._draw_eta(fig, colors, k, show_title)
        errors: list[str] = []
        curves = build_curves(view, self.sets, self.selected_items(), errors)
        ref = self.ref_box.currentData()
        if curves and self.diff_box.isChecked() and self._can_compare() and ref is not None:
            self.diffs = differences(curves, ref)
        if self.diffs:
            ax, axd = fig.subplots(2, 1, sharex=True, gridspec_kw={"height_ratios": [3, 1.35]})
            self._style_axes(axd, colors)
        else:
            ax, axd = fig.add_subplot(111), None
        self._style_axes(ax, colors)

        if not curves:
            if not self.sets:
                msg = (tr("No data loaded.\n\nAdd a result folder, .dat files or tables (.csv, .xlsx)\n"
                       "on the left (or drop them here)."))
            elif view.group != "response" and not self.selected_items():
                msg = (tr("Tick one or more frequencies on the left.") if view.group == "series"
                       else tr("Tick one or more files on the left."))
            else:
                msg = tr("The visible data has nothing for this plot.")
            if errors:
                msg += "\n\n" + "\n".join(errors)
            ax.text(0.5, 0.5, msg, ha="center", va="center", transform=ax.transAxes,
                    color=colors["text"], alpha=0.7, fontsize=10)
            ax.set_xticks([])
            ax.set_yticks([])
            ax.grid(False)
            fig.tight_layout()
            return None

        align = self.align_box.isChecked() and view.group == "series" and view.kind != "hysteresis"
        if align:
            for c in curves:
                ok = np.flatnonzero(np.isfinite(c.y))
                if ok.size:
                    c.x = c.x - c.x[ok[0]]
        hover: list[dict] = []
        fmt = self._formatter(view)
        is_resp = view.group == "response"
        for c in curves:
            kw = dict(color=c.color, label=c.label or None, linestyle=c.linestyle)
            if is_resp or (c.table and c.err is not None):
                if self.errors_box.isChecked() and c.err is not None and np.any(np.isfinite(c.err)):
                    ax.errorbar(c.x, c.y, yerr=np.where(np.isfinite(c.err), c.err, 0.0), marker=c.marker, ms=5 * g,
                                lw=1.3 * g, capsize=3 * g, elinewidth=1.0 * g, mfc=c.color, **kw)
                else:
                    ax.plot(c.x, c.y, marker=c.marker, ms=5 * g, lw=1.3 * g, mfc=c.color, **kw)
            elif c.table and c.marker:
                ax.plot(c.x, c.y, marker=c.marker, ms=4.5 * g, lw=1.1 * g, mfc=c.color, **kw)
            else:
                ax.plot(c.x, c.y, lw=1.1 * g, **kw)
            hover.append({"x": c.x, "y": c.y, "err": c.err, "curve": c, "kind": "data", "fmt": fmt})
            if self.peaks_box.isChecked() and view.group == "series" and view.kind != "hysteresis" and not c.table:
                hover += self._peaks(ax, c, view, fmt)

        if is_resp:
            ax.axvline(1.0, color=colors["text"], ls=":", lw=0.8, alpha=0.6)   # resonance Ω = 1
            if view.kind in ("phase", "phase_angle"):
                for y in (0, -90, -180):
                    ax.axhline(y, color=colors["text"], ls="--", lw=0.6, alpha=0.5)
        elif view.kind in ("cm_x", "cm_y", "amp_left_right", "crests_troughs", "tank", "angle"):
            ax.axhline(0, color=colors["text"], ls="--", lw=0.6, alpha=0.4)
        if view.kind == "hysteresis":
            ax.set_aspect("equal", adjustable="datalim")

        title = view.title
        items = sorted({c.item for c in curves if c.item})
        if view.group == "series" and len(items) == 1:
            title += f"  —  {freq_label(items[0])}"
        if show_title:
            ax.set_title(title, color=colors["text"], fontsize=10.5 * k, fontweight="bold")
        xlabel = tr("Time from the start of the window (s)") if align else view.xlabel
        ax.set_ylabel(view.ylabel, color=colors["text"])
        if axd is not None:
            self._draw_differences(axd, view, colors, is_resp, k)
            axd.set_xlabel(xlabel, color=colors["text"])
            ax.tick_params(labelbottom=False)
        else:
            ax.set_xlabel(xlabel, color=colors["text"])
        if show_legend and any(c.label for c in curves):
            leg = ax.legend(fontsize=8.5 * k, frameon=True, facecolor=colors["ax"], edgecolor=colors["text"],
                            labelcolor=colors["text"], loc="best")
            leg.get_frame().set_linewidth(0.5)
        if errors:
            self.message.emit(tr("Some files could not be read: ") + "; ".join(errors))
        if self.diff_box.isChecked() and self._can_compare() and not self.diffs and curves:
            self.peak_stats.append(tr("Difference: no curve of the other sets matches one of the reference."))
        fig.tight_layout()
        return hover

    # ---------------------------------------------------------------- difference to a reference set
    def _can_compare(self) -> bool:
        view = self.current_view()
        return view.kind not in ("eta", "hysteresis") and sum(s.visible for s in self.sets) >= 2

    def _fill_ref_box(self):
        cur = self.ref_box.currentData()
        self.ref_box.blockSignals(True)
        self.ref_box.clear()
        for i, s in enumerate(self.sets):
            if s.visible:
                self.ref_box.addItem(s.label, i)
        j = self.ref_box.findData(cur) if cur is not None else -1
        self.ref_box.setCurrentIndex(j if j >= 0 else 0)
        self.ref_box.blockSignals(False)
        can = self._can_compare()
        self.diff_box.setVisible(can)
        self.ref_box.setVisible(can)

    def _draw_differences(self, axd, view: View, colors: dict, is_resp: bool, k: float = 1.0):
        g = getattr(self, "_g", 1.0)
        axd.axhline(0, color=colors["text"], ls="-", lw=0.7, alpha=0.6)
        for d in self.diffs:
            c = d.curve
            kw = dict(color=c.color, linestyle=c.linestyle)
            if is_resp or c.table:
                if self.errors_box.isChecked() and d.err is not None and np.any(np.isfinite(d.err)):
                    axd.errorbar(d.x, d.d, yerr=np.where(np.isfinite(d.err), d.err, 0.0), marker=c.marker or "o",
                                 ms=4 * g, lw=1.1 * g, capsize=2.5 * g, elinewidth=0.9 * g, mfc=c.color, **kw)
                else:
                    axd.plot(d.x, d.d, marker=c.marker or "o", ms=4 * g, lw=1.1 * g, mfc=c.color, **kw)
            else:
                axd.plot(d.x, d.d, lw=1.0 * g, **kw)
            self.peak_stats.append(d.describe(view.unit))
        ref = self.ref_box.currentText()
        axd.set_ylabel(f"Δ {view.y_short}" + (f" ({view.unit.strip()})" if view.unit.strip() else ""),
                       color=colors["text"])
        axd.text(0.995, 0.96, tr("minus {ref}").format(ref=ref), transform=axd.transAxes, ha="right", va="top",
                 color=colors["text"], alpha=0.7, fontsize=8 * k)

    # ---------------------------------------------------------------- η(x, t)
    def _eta_sources(self) -> list[tuple[ResultSet, str]]:
        out = []
        for rs in self.sets:
            if rs.visible and not rs.is_table:
                out += [(rs, f) for f in self.selected_items() if f in rs.freqs("eta")]
        return out

    def _draw_eta(self, fig: Figure, colors: dict, k: float, show_title: bool):
        ax = fig.add_subplot(111)
        self._style_axes(ax, colors, grid=False)
        src = self._eta_sources()
        field = None
        if src:
            rs, f = src[0]
            folder = rs.source if rs.is_folder else rs.source.parent
            try:
                field = load_eta(folder, f)
            except Exception as e:  # noqa: BLE001 — shown on the plot
                self.message.emit(tr("η of {f} could not be read: {e}").format(f=f, e=e))
        if field is None:
            msg = (tr("Tick a frequency on the left.") if not self.selected_items() else
                   tr("No η(x, t) for the frequencies ticked.\n\nIt is saved with the results "
                   "(result_<f>.npz, and eta_profile_<f>.dat when\n[output] save_eta is on)."))
            ax.text(0.5, 0.5, msg, ha="center", va="center", transform=ax.transAxes,
                    color=colors["text"], alpha=0.7, fontsize=10)
            ax.set_xticks([])
            ax.set_yticks([])
            fig.tight_layout()
            return None
        lim = color_limit(field.zeta)
        cmap = mpl.colormaps["RdBu_r"].with_extremes(bad=colors["ax"])    # not detected: background
        im = ax.imshow(np.ma.masked_invalid(field.zeta), origin="lower", aspect="auto", cmap=cmap,
                       vmin=-lim, vmax=lim, interpolation="nearest",
                       extent=(field.xi[0], field.xi[-1], field.t[0], field.t[-1]))
        cb = fig.colorbar(im, ax=ax, pad=0.015, use_gridspec=True)
        cb.set_label(tr("ζ = η − h (mm)"), color=colors["text"])
        cb.ax.tick_params(colors=colors["text"], direction="in")
        cb.outline.set_edgecolor(colors["text"])
        cb.outline.set_linewidth(0.6)
        ax.set_xlabel(field.xlabel, color=colors["text"])
        ax.set_ylabel(field.tlabel, color=colors["text"])
        if show_title:
            ax.set_title(tr("Free surface η(x, t)  —  {freq_label}  ·  {label}").format(freq_label=freq_label(f), label=rs.label), color=colors["text"],
                         fontsize=10.5 * k, fontweight="bold")
        nan = 100 * float(np.mean(~np.isfinite(field.zeta)))
        self.peak_stats.append(tr("{label} · {freq_label}:  mean level h = {h_mm:.2f} mm  ·  colour scale ±{lim:.2f} mm (99 % of |ζ|)  ·  {shape} frames × {shape2} positions  ·  {nan:.2f} % not detected  ·  {name}").format(label=rs.label, freq_label=freq_label(f), h_mm=field.h_mm, lim=lim, shape=field.zeta.shape[0], shape2=field.zeta.shape[1], nan=nan, name=field.source.name))
        if len(src) > 1:
            self.peak_stats.append(tr("One frequency at a time: the first one ticked is shown ({others} not shown).")
                                   .format(others=", ".join(f"{s.label} · {freq_label(x)}" for s, x in src[1:])))
        fig.tight_layout()
        return {"ax": ax, "image": field}

    # ---------------------------------------------------------------- η(x) at one instant
    def _eta_field(self):
        """(result set, frequency, EtaField) of the first frequency ticked with η, or None."""
        src = self._eta_sources()
        if not src:
            return None
        rs, f = src[0]
        folder = rs.source if rs.is_folder else rs.source.parent
        try:
            field = load_eta(folder, f)
        except Exception as e:  # noqa: BLE001 — shown on the plot
            self.message.emit(tr("η of {f} could not be read: {e}").format(f=f, e=e))
            return None
        return None if field is None else (rs, f, field)

    def _instant_text(self, field, i: int) -> str:
        t = f"t = {field.t[i]:.3f} s" if field.t_s else tr("frame {t:.0f}").format(t=field.t[i])
        return f"{t}  ({i + 1} / {field.t.size})"

    def _draw_eta_profile(self, fig: Figure, colors: dict, k: float, show_title: bool, saving: bool):
        """The free surface of one frame as a continuous curve, along the tank from 0 to L
        (results_eta.continuous_profile): only where it was detected, nothing towards the walls."""
        ax = fig.add_subplot(111)
        self._style_axes(ax, colors)
        got = self._eta_field()
        if got is None:
            msg = (tr("Tick a frequency on the left.") if not self.selected_items() else
                   tr("No η(x, t) for the frequencies ticked.\n\nIt is saved with the results "
                   "(result_<f>.npz, and eta_profile_<f>.dat when\n[output] save_eta is on)."))
            ax.text(0.5, 0.5, msg, ha="center", va="center", transform=ax.transAxes,
                    color=colors["text"], alpha=0.7, fontsize=10)
            ax.set_xticks([])
            ax.set_yticks([])
            if not saving:
                self.instant_slider.setRange(0, 0)
                self.instant_label.setText(" ")
            fig.tight_layout()
            return None
        rs, f, field = got
        n = field.t.size
        if not saving:
            self.instant_slider.blockSignals(True)
            self.instant_slider.setRange(0, n - 1)
            self.instant_slider.blockSignals(False)
        i = min(max(self.instant_slider.value(), 0), n - 1)
        frac = position_fraction(field)
        p = continuous_profile(frac, field.zeta[i])
        h = field.h_mm
        lim = zeta_limit(field.zeta)
        g = self._g
        color = rs.color
        ax.axhline(h, color=colors["text"], lw=0.8 * g, ls=":", alpha=0.6)
        ax.text(1.0, h, " h", transform=ax.get_yaxis_transform(), va="center", ha="left",
                color=colors["text"], alpha=0.8, fontsize=9 * k, clip_on=False)
        pts = None
        if self.points_box.isChecked():
            pts, = ax.plot(p.x_points, p.zeta_points + h, ".", ms=2.2 * g, color=colors["text"], alpha=0.35,
                           ls="none", label=tr("detected (one per pixel column)"))
        meas = np.where(p.measured, p.zeta, np.nan) + h
        gap = np.where(~p.measured, p.zeta, np.nan) + h
        line, = ax.plot(p.x, meas, lw=1.6 * g, color=color, label=tr("free surface"))
        bridge, = ax.plot(p.x, gap, lw=1.2 * g, color=color, ls="--", alpha=0.8)
        ax.set_xlim(0.0, 1.0)
        ax.set_xticks([0.0, 1.0])
        ax.set_xticklabels(["0", "L"])
        ax.set_ylim(h - lim, h + lim)
        ax.set_xlabel("x", color=colors["text"])
        ax.set_ylabel(tr("η (mm)"), color=colors["text"])
        title = None
        if show_title:
            title = ax.set_title(tr("Free surface η(x)  —  {freq_label}  ·  {label}  ·  {split}").format(freq_label=freq_label(f), label=rs.label, split=self._instant_text(field, i).split('  (')[0]),
                                 color=colors["text"], fontsize=10.5 * k, fontweight="bold")
        if self.points_box.isChecked() and self.legend_box.isChecked():
            leg = ax.legend(loc="upper right", fontsize=8 * k, frameon=False)
            for t in leg.get_texts():
                t.set_color(colors["text"])
        self.peak_stats.append(
            tr("{label} · {freq_label}:  mean level h = {h:.2f} mm  ·  continuous curve through the centre of each step of the detection (monotone cubic), only where the surface was detected  ·  {shape} frames × {shape2} positions  ·  {name}").format(label=rs.label, freq_label=freq_label(f), h=h, shape=field.zeta.shape[0], shape2=field.zeta.shape[1], name=field.source.name))
        if len(self._eta_sources()) > 1:
            self.peak_stats.append(tr("One frequency at a time: the first one ticked is shown."))
        fig.tight_layout()
        if not saving:
            self._prof = {"field": field, "frac": frac, "line": line, "bridge": bridge, "points": pts,
                          "title": title, "rs": rs, "freq": f}
            self.instant_label.setText(self._instant_text(field, i))
            self._set_gap_note(p)
        return None

    def _set_gap_note(self, p):
        """The gaps of the detection bridged at this instant, after the time (they are dashed)."""
        if p.gaps:
            self.instant_label.setText(self.instant_label.text()
                                       + (tr('  ·  {gaps} gaps bridged (dashed)') if p.gaps != 1 else tr('  ·  {gaps} gap bridged (dashed)')).format(gaps=p.gaps))

    def _instant_changed(self, i: int):
        """Moves the profile to another frame without drawing the whole figure again."""
        pr = self._prof
        if pr is None or self.current_view().key != "s_eta_profile":
            return
        field = pr["field"]
        i = min(max(i, 0), field.t.size - 1)
        p = continuous_profile(pr["frac"], field.zeta[i])
        h = field.h_mm
        pr["line"].set_data(p.x, np.where(p.measured, p.zeta, np.nan) + h)
        pr["bridge"].set_data(p.x, np.where(~p.measured, p.zeta, np.nan) + h)
        if pr["points"] is not None:
            pr["points"].set_data(p.x_points, p.zeta_points + h)
        if pr["title"] is not None:
            pr["title"].set_text(tr("Free surface η(x)  —  {freq_label}  ·  {label}  ·  {split}").format(freq_label=freq_label(pr['freq']), label=pr['rs'].label, split=self._instant_text(field, i).split('  (')[0]))
        self.instant_label.setText(self._instant_text(field, i))
        self._set_gap_note(p)
        self.canvas.draw_idle()

    def _export_profile(self, path: Path) -> Path | None:
        """The continuous curve of the instant shown: x / L and η (mm); and the detected samples."""
        pr = self._prof
        if pr is None:
            self.message.emit(tr("Nothing to export: the plot is empty."))
            return None
        field = pr["field"]
        i = min(max(self.instant_slider.value(), 0), field.t.size - 1)
        p = continuous_profile(pr["frac"], field.zeta[i])
        h = field.h_mm
        when = self._instant_text(field, i).split("  (")[0]
        who = f"{pr['rs'].label} · {freq_label(pr['freq'])} · {when}"
        names = [tr("{who}: x / L (curve)").format(who=who), tr("{who}: η (mm, curve)").format(who=who), tr("{who}: bridges a gap (1/0)").format(who=who),
                 tr("{who}: x / L (detected)").format(who=who), tr("{who}: η (mm, detected)").format(who=who)]
        cols = [p.x, p.zeta + h, (~p.measured).astype(float), p.x_points, p.zeta_points + h]
        try:
            out = write_table(Path(path), names, cols)
        except (OSError, TableError) as e:
            self.message.emit(tr("Not exported: {e}").format(e=e))
            return None
        self.message.emit(tr("Profile exported ({when}): {out}").format(when=when, out=out))
        return out

    # ---------------------------------------------------------------- a point of a response curve -> its video
    def _on_click(self, ev):
        view = self.current_view()
        if (view.group != "response" or ev.button != 1 or ev.dblclick
                or str(getattr(self.toolbar, "mode", ""))):
            return
        hit = self.hover.nearest(ev)
        if hit is None:
            return
        s, i = hit
        c = s["curve"]
        if c.table:
            return
        rs = self.sets[c.set_index]
        freq = self.freq_at(rs, float(s["x"][i]))
        if freq is None:
            self.message.emit(tr("{label}: no time series of Ω = {s:.3f} in this folder.").format(label=rs.label, s=s['x'][i]))
            return
        h = self.canvas.height()
        pos = self.canvas.mapToGlobal(QPoint(int(ev.x / self.canvas.devicePixelRatioF()),
                                             int(h - ev.y / self.canvas.devicePixelRatioF())))
        self._exec_menu(self.point_menu(rs, freq), pos)

    @staticmethod
    def freq_at(rs: ResultSet, omega: float) -> str | None:
        """The frequency code of a result set whose Ω is ``omega`` (± 0.0015)."""
        codes = {f for (_k, f) in rs.series if not f.endswith("d")}
        best = None
        for f in codes:
            try:
                d = abs(float(f) / 1000 - omega)
            except ValueError:
                continue
            if d <= 0.0015 and (best is None or d < best[0]):
                best = (d, f)
        return best[1] if best else None

    def point_menu(self, rs: ResultSet, freq: str) -> QMenu:
        m = QMenu(self)
        head = m.addAction(f"{rs.label}  ·  {freq_label(freq)}")
        head.setEnabled(False)
        m.addSeparator()
        folder = rs.source if rs.is_folder else rs.source.parent
        for key, text in self.POINT_VIEWS:
            v = VIEW_BY_KEY[key]
            ok = freq in rs.freqs(v.kind) and (v.kind != "eta" or has_eta(folder, freq))
            a = m.addAction(text)
            a.setEnabled(ok)
            a.triggered.connect(lambda _c=False, k=key: self.open_frequency(freq, k))
        m.addSeparator()
        idx = self.replay_lookup(folder, freq) if self.replay_lookup is not None else None
        a = m.addAction(tr("Replay in Processing (this session)"))
        a.setEnabled(idx is not None)
        a.setToolTip("" if idx is not None else tr("Only for videos processed since the program was opened"))
        a.triggered.connect(lambda: self.replay_requested.emit(folder, freq))
        video = self.video_lookup(folder, freq) if self.video_lookup is not None else None
        a = m.addAction(tr("Open the video"))
        a.setEnabled(video is not None)
        if video is not None:
            a.setToolTip(str(video))
            a.triggered.connect(lambda: self._open_url(QUrl.fromLocalFile(str(video))))
        return m

    @staticmethod
    def _exec_menu(menu: QMenu, pos):
        menu.exec(pos)                        # replaced in the tests

    @staticmethod
    def _open_url(url: QUrl):
        QDesktopServices.openUrl(url)         # replaced in the tests

    def open_frequency(self, freq: str, view_key: str):
        """Shows one frequency on a time-series view; '← back' returns to the response curve."""
        back = self.current_view().key
        v = VIEW_BY_KEY[view_key]
        self._selected[v.group] = [freq]
        self._select_view(view_key)
        if VIEW_BY_KEY[back].group == "response":
            self._back_view = back
            self.back_button.setText(f"← {VIEW_BY_KEY[back].title.split('  ')[0]}")
            self.back_button.show()
        self._refresh_items()
        self.redraw()

    def go_back(self):
        if self._back_view is not None:
            self._select_view(self._back_view)

    def _peaks(self, ax, c: Curve, view: View, fmt) -> list[dict]:
        pk = find_peaks_auto(c.x, c.y)
        if pk.i_max.size == 0 and pk.i_min.size == 0:
            return []
        ax.plot(c.x[pk.i_max], c.y[pk.i_max], "^", ms=6, color=c.color, mec="black", mew=0.5, ls="none")
        ax.plot(c.x[pk.i_min], c.y[pk.i_min], "v", ms=6, color=c.color, mec="black", mew=0.5, ls="none")
        st = pk.stats(c.y)
        u = view.unit
        name = c.label or view.y_short
        per = (tr(" · period {st:.3f} s ({v:.3f} Hz)").format(st=st['period'], v=1 / st['period'])
               if np.isfinite(st["period"]) and st["period"] > 0 else "")
        sd = lambda v: f" (σ {v:.3f})" if np.isfinite(v) else ""  # noqa: E731
        self.peak_stats.append(
            tr("{name}:  {st} maxima, mean {st2:+.3f}{u}{sd}  ·  {st3} minima, mean {st4:+.3f}{u}{sd2}  ·  semi-amplitude {st5:.3f}{u}{per}").format(name=name, st=st['n_max'], st2=st['mean_max'], u=u, sd=sd(st['std_max']), st3=st['n_min'], st4=st['mean_min'], sd2=sd(st['std_min']), st5=st['semi_amplitude'], per=per))
        out = []
        for kind, idx in (("max", pk.i_max), ("min", pk.i_min)):
            out.append({"x": c.x[idx], "y": c.y[idx], "err": None, "curve": c, "kind": kind, "fmt": fmt})
        return out

    @staticmethod
    def _formatter(view: View):
        def fmt(s: dict, i: int) -> tuple[str, str]:
            c: Curve = s["curve"]
            x, y = s["x"][i], s["y"][i]
            name = c.label or c.file.name
            head = {"max": "maximum", "min": "minimum"}.get(s["kind"], "")
            if view.group == "response":
                xs = f"Ω = {x:.3f}"
            elif view.kind == "hysteresis":
                xs = tr("tank = {x:+.3f} mm").format(x=x)
            elif view.group == "series":
                xs = f"t = {x:.3f} s"
            else:
                xs = f"x = {x:.6g}"
            ys = f"{view.y_short} = {y:.6g}" if view.group == "other" else f"{view.y_short} = {y:.4g}{view.unit}"
            if c.sub:
                ys = f"{c.sub}: " + ys
            err = s.get("err")
            if err is not None and np.isfinite(err[i]):
                ys += f" ± {err[i]:.3g}{view.unit}"
            box = "\n".join(p for p in (name, head, xs, ys) if p)
            line = "  ·  ".join(p for p in (name, head, xs, ys, c.file.name) if p)
            return box, line
        return fmt

    def _set_readout(self, text: str):
        self.readout.setText(text or tr("Move the mouse over the plot to read the values of the nearest point. "
                                     "Zoom: magnifier tool (drag a box); Home: back to the full view."))

    # ================================================================ session (what is reopened next time)
    def session_state(self) -> dict:
        """The loaded entries (source, name, colour, shown, columns of a table), the plot, the
        frequencies / files ticked and the options."""
        from dataclasses import asdict
        sets = []
        for rs in self.sets:
            d = {"source": str(rs.source), "label": rs.label, "color": rs.color, "visible": rs.visible,
                 "table": rs.is_table}
            if rs.is_table:
                d["plots"] = [asdict(pl) for pl in rs.plots]
            sets.append(d)
        ref = self.ref_box.currentData()
        return {"sets": sets, "view": self.current_view().key, "selected": dict(self._selected),
                "options": {k: b.isChecked() for k, b in self._option_boxes().items()},
                "reference": str(self.sets[ref].source) if ref is not None and ref < len(self.sets) else None}

    def _option_boxes(self) -> dict:
        return {"errors": self.errors_box, "peaks": self.peaks_box, "align": self.align_box,
                "legend": self.legend_box, "difference": self.diff_box}

    def restore_state(self, st: dict) -> list[str]:
        """Loads the entries of :meth:`session_state` again; returns those no longer found."""
        from .tables import CurveSpec, TablePlot
        missing = []
        for d in st.get("sets", []):
            p = Path(d.get("source", ""))
            if not p.exists() or self.find_set(p) is not None:
                if not p.exists():
                    missing.append(str(p))
                continue
            try:
                if p.is_dir():
                    rs = scan_folder(p, d.get("label"))
                elif d.get("table"):
                    rs = load_table(p, d.get("label"))
                    if d.get("plots"):
                        rs.plots = [TablePlot(**{**pl, "curves": [CurveSpec(**c) for c in pl.get("curves", [])]})
                                    for pl in d["plots"]][:len(rs.tables)]
                else:
                    rs = load_file(p, d.get("label"))
            except Exception:  # noqa: BLE001 — a file that changed: left out
                missing.append(str(p))
                continue
            rs.color = d.get("color") or self._next_color()
            rs.visible = bool(d.get("visible", True))
            self.sets.append(rs)
        sel = st.get("selected") or {}
        self._selected = {"series": list(sel.get("series", [])), "other": list(sel.get("other", []))}
        for k, b in self._option_boxes().items():
            if k in st.get("options", {}):
                b.blockSignals(True)
                b.setChecked(bool(st["options"][k]))
                b.blockSignals(False)
        self._fill_set_list()
        self._fill_views()
        if st.get("view") in VIEW_BY_KEY:
            self._select_view(st["view"])
        ref = st.get("reference")
        if ref:
            i = next((k for k, s in enumerate(self.sets) if str(s.source) == ref), None)
            j = self.ref_box.findData(i) if i is not None else -1
            if j >= 0:
                self.ref_box.setCurrentIndex(j)
        self._refresh_items()
        self.redraw()
        return missing

    # ================================================================ export
    def plotted_curves(self) -> list[Curve]:
        """The curves of the plot shown, as drawn (time aligned if asked)."""
        view = self.current_view()
        curves = build_curves(view, self.sets, self.selected_items())
        if self.align_box.isChecked() and view.group == "series" and view.kind != "hysteresis":
            for c in curves:
                ok = np.flatnonzero(np.isfinite(c.y))
                if ok.size:
                    c.x = c.x - c.x[ok[0]]
        return curves

    def export_data(self, path) -> Path | None:
        """Every curve of the plot shown: its x, y (and error) columns, side by side."""
        view = self.current_view()
        if view.key == "s_eta_profile":
            return self._export_profile(Path(path))
        curves = self.plotted_curves()
        if not curves:
            self.message.emit(tr("Nothing to export: the plot is empty."))
            return None
        xname = view.xlabel if view.group != "other" else "x"
        yname = view.ylabel if view.group != "other" else "y"
        names, cols = [], []
        for c in curves:
            who = c.label or (f"{c.file.name} · {c.sub}" if c.sub else c.file.name)
            names += [f"{who}: {xname}", f"{who}: {yname}"]
            cols += [np.asarray(c.x, float), np.asarray(c.y, float)]
            if c.err is not None and np.any(np.isfinite(c.err)):
                names.append(tr("{who}: error").format(who=who))
                cols.append(np.asarray(c.err, float))
        try:
            out = write_table(Path(path), names, cols)
        except (OSError, TableError) as e:
            self.message.emit(tr("Not exported: {e}").format(e=e))
            return None
        self.message.emit((tr('Data exported ({len} curves): {out}') if len(curves) != 1 else tr('Data exported ({len} curve): {out}')).format(len=len(curves), out=out))
        return out

    def _export_data(self):
        start = str((self.last_dir or Path.home()) / (self.current_view().key + ".csv"))
        path, _ = QFileDialog.getSaveFileName(self, tr("Export the data of the plot"), start,
                                              tr("CSV (*.csv);;Excel (*.xlsx);;Text for MATLAB (*.dat)"))
        if path:
            if Path(path).suffix.lower() not in (".csv", ".xlsx", ".dat"):
                path += ".csv"
            self.export_data(path)

    def _save_figure(self):
        dlg = ExportDialog(self, zoomed=True)
        if not self._exec_export_dialog(dlg):
            return
        dlg.remember()
        st = dlg.style()
        start = str((self.last_dir or Path.home()) / f"{self.current_view().key}.{st.fmt}")
        path, _ = QFileDialog.getSaveFileName(self, tr("Save figure"), start, f"{tr(FORMATS[st.fmt])} (*.{st.fmt})")
        if path:
            self.save_figure(path, st)

    @staticmethod
    def _exec_export_dialog(dlg) -> int:
        return dlg.exec()                     # replaced in the tests

    def save_figure(self, path, style: ExportStyle | None = None) -> Path:
        """The plot shown, on a white background, with the size / font / format of ``style``."""
        style = style or ExportStyle()
        path = Path(path)
        if path.suffix.lower().lstrip(".") not in FORMATS:
            path = path.with_suffix("." + style.fmt)
        fig = Figure(figsize=(style.width_cm * CM, style.height_cm * CM), dpi=style.dpi)
        stats, diffs = self.peak_stats, self.diffs      # the export must not touch what is shown
        self.peak_stats = []
        rc = dict(FONT)
        rc.update(figure_rc(style))
        with mpl.rc_context(rc):
            with warnings.catch_warnings():       # LaTeX look: the texts are made mathtext just below
                warnings.filterwarnings("ignore", message="Glyph .* missing from font")
                self._draw(fig, LIGHT, style)
            if style.keep_zoom and self.figure.axes and fig.axes:
                fig.axes[0].set_xlim(self.figure.axes[0].get_xlim())
                fig.axes[0].set_ylim(self.figure.axes[0].get_ylim())
            apply_text_style(fig, style)
            fig.tight_layout()                       # again: the texts changed size (LaTeX look)
            fig.savefig(path, facecolor="white", dpi=style.dpi)
        self.peak_stats, self.diffs = stats, diffs
        self.message.emit(tr("Figure saved: {path}").format(path=path))
        return path
