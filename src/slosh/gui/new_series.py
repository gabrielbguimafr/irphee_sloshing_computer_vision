"""A new test series from one already set up: copy what does not change, ask only what does.

A series of the laboratory usually differs from the previous one only by the
water depth and the folder of the videos: same tank, camera, dots, filters
and reading. :func:`series_values` takes the settings of the *base* series
and keeps from the new configuration only its name, its videos and its
results folder:

- copied: tank width, ROIs (surface, dots, per-frequency columns), detection
  and filter, reading, outputs, error bars, analyses, the choices of the
  calibration (scale, centre, rest frames; the frame and the free-decay
  video when given by their code, e.g. ``0900`` / ``1000d``);
- the water depth: given (the base one when not changed);
- the runs: the frequencies of the new videos; those the base series had
  keep their time window (and y_max_search / columns), the others are listed
  to be filled in; the base frequencies without a video here are reported;
- never copied: the calibration itself (new videos, maybe another depth: a
  new calibration is made) and the MATLAB files.

:class:`SeriesBar` is the bar of the Configuration page that offers it while
a new configuration is not saved yet.
"""

from __future__ import annotations

from ..i18n import tr

import copy
import re
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton

from .validators import DecimalSpinBox

_CODE = re.compile(r"^[0-9]{4}d?$")


def series_values(base: dict, new: dict, depth_mm: float | None, codes: list[str]) -> tuple[dict, dict]:
    """``base``/``new``: ConfigDoc values of the base series and of the new configuration as it is.
    Returns (values for the new configuration, report): report = kept / new / dropped run codes."""
    v = copy.deepcopy(base)
    v[""] = copy.deepcopy(new[""])
    desc = str(base[""].get("description", "")).strip()
    base_name = str(base[""].get("name", "")).strip()
    if not v[""].get("description"):
        v[""]["description"] = tr("Set up from {base_name}").format(base_name=base_name) + (f" ({desc})" if desc else "")
    p, np_ = v["paths"], new["paths"]
    for k in ("video", "output_data", "output_figures"):
        p[k] = np_.get(k, p.get(k))
    p["calibration"] = None                     # a new calibration (default <results>/data/calibration.json)
    for k in ("decay_calibration", "wall_offsets"):
        if k in p:
            p[k] = None
    if depth_mm is not None and depth_mm > 0:
        v["tank"]["water_depth_mm"] = float(depth_mm)
    c = v.get("calibration", {})
    for k in ("wall_video", "decay_video"):
        if k in c and not _CODE.match(str(c[k] or "")):
            c[k] = ""                           # a path of the base series: the default of the new one

    r = base["runs"]
    windows = {str(f): (a, b) for f, a, b in zip(r["freq"], r["t_start"], r["t_end"])}
    ymf = {str(k): x for k, x in base["detection"].get("y_max_search_freq", {}).items()}
    rxf = {str(k): x for k, x in base.get("roi_x_freq", {}).items()}
    codes = sorted({c for c in codes if re.fullmatch(r"[0-9]{4}", c)})
    kept = [f for f in codes if f in windows]
    v["runs"] = {"freq": kept, "t_start": [windows[f][0] for f in kept], "t_end": [windows[f][1] for f in kept]}
    v["detection"]["y_max_search_freq"] = {f: ymf[f] for f in kept if f in ymf}
    v["roi_x_freq"] = {f: rxf[f] for f in kept if f in rxf}
    report = {"base": base_name, "kept": kept, "new": [f for f in codes if f not in windows],
              "dropped": sorted(f for f in windows if f not in codes),
              "depth_changed": depth_mm is not None and float(depth_mm) != float(base["tank"]["water_depth_mm"])}
    return v, report


def report_text(rep: dict, depth_mm: float) -> str:
    parts = [tr("Settings copied from {rep}: tank, ROIs, detection and filter, reading, outputs, calibration choices.").format(rep=rep['base'])]
    runs = tr("{len} run(s) keep the time windows of {rep}").format(len=len(rep['kept']), rep=rep['base'])
    if rep["new"]:
        runs += (tr("; {len} new with the whole video as their window ({join}{v})").format(len=len(rep['new']), join=', '.join(rep['new'][:8]), v='…' if len(rep['new']) > 8 else ''))
    if rep["dropped"]:
        runs += (tr("; not in this folder: {join}{v}").format(join=', '.join(rep['dropped'][:8]), v='…' if len(rep['dropped']) > 8 else ''))
    parts.append(runs + ".")
    check = tr("Check the surface ROI on the frame of these videos")
    check += (tr(" (water depth {depth_mm:g} mm: the water line moves)").format(depth_mm=depth_mm) if rep["depth_changed"] else "")
    parts.append(check + tr(", then calibrate: new videos need their own calibration."))
    return " ".join(parts)


class SeriesBar(QFrame):
    """'Start from an existing series: [▼] depth [ ] [Copy its settings]'."""
    copy_requested = Signal(object, float)      # base .toml, water depth (mm)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("infoBox")
        self.base_box = QComboBox()
        self.base_box.setMinimumContentsLength(18)
        self.base_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.base_box.setToolTip(tr("A configuration already set up (the same tank and camera)"))
        self.base_box.currentIndexChanged.connect(self._base_changed)
        self.depth = DecimalSpinBox()
        self.depth.setRange(1, 10000)
        self.depth.setDecimals(1)
        self.depth.setSuffix(tr(" mm"))
        self.depth.setToolTip(tr("Still-water depth of the new series"))
        self.copy_button = QPushButton(tr("Copy its settings"))
        self.copy_button.setToolTip(tr("Tank, ROIs, detection, reading, outputs and the runs of the frequencies found "
                                    "here;\nnot the calibration. Undo (Ctrl+Z) goes back."))
        self.copy_button.clicked.connect(
            lambda: self.base_box.currentData() and self.copy_requested.emit(Path(self.base_box.currentData()),
                                                                            self.depth.value()))
        h = QHBoxLayout(self)
        h.setContentsMargins(10, 6, 10, 6)
        h.addWidget(QLabel(tr("Start from an existing series:")))
        h.addWidget(self.base_box, 1)
        h.addWidget(QLabel(tr("water depth")))
        h.addWidget(self.depth)
        h.addWidget(self.copy_button)
        self._depths: dict[str, float] = {}

    def set_candidates(self, paths: list[Path]):
        from ..library import read_info
        self.base_box.blockSignals(True)
        self.base_box.clear()
        self._depths = {}
        for p in paths:
            info = read_info(Path(p))
            if info.error:
                continue
            depth = tr(" · {depth_mm:g} mm").format(depth_mm=info.depth_mm) if info.depth_mm else ""
            self.base_box.addItem(f"{info.name}{depth}  —  {Path(p).parent.name}", str(p))
            if info.depth_mm:
                self._depths[str(p)] = float(info.depth_mm)
        self.base_box.blockSignals(False)
        self.setVisible(self.base_box.count() > 0)
        self._base_changed()

    def select(self, path: Path) -> None:
        """Chooses ``path`` as the base (added to the list when it is not there)."""
        from ..library import read_info
        k = next((i for i in range(self.base_box.count())
                  if Path(self.base_box.itemData(i)).resolve() == Path(path).resolve()), -1)
        if k < 0:
            info = read_info(Path(path))
            depth = tr(" · {depth_mm:g} mm").format(depth_mm=info.depth_mm) if info.depth_mm else ""
            self.base_box.insertItem(0, f"{info.name}{depth}  —  {Path(path).parent.name}", str(path))
            if info.depth_mm:
                self._depths[str(path)] = float(info.depth_mm)
            k = 0
        self.base_box.setCurrentIndex(k)
        self.setVisible(True)
        self._base_changed()

    def _base_changed(self, *_):
        d = self._depths.get(str(self.base_box.currentData()))
        if d:
            self.depth.setValue(d)
        self.copy_button.setEnabled(self.base_box.count() > 0)
