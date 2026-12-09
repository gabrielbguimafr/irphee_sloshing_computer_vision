"""Dialog of "Export replay as video" (Processing page, File menu)."""

from __future__ import annotations

from ..i18n import tr

import re
from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QSpinBox,
    QApplication,
)

from .export import ExportOptions, export_recording, frame_indices, frame_step_and_fps, render_one

SPEEDS = (0.1, 0.25, 0.5, 1.0, 2.0, 4.0)
SCALES = (1.0, 1.5, 2.0)


def _settings() -> QSettings:
    return QSettings("slosh", "slosh-gui")


def _safe(name: str) -> str:
    s = "".join(c if c.isalnum() or c in "-." else "_" for c in name)
    return re.sub("_+", "_", s).strip("_") or "replay"


def default_dir(fallback: Path | None) -> Path:
    last = _settings().value("export/dir", "", str)
    if last and Path(last).is_dir():
        return Path(last)
    return fallback if fallback is not None else Path.home()


class ExportDialog(QDialog):
    """Choose the recording, the range and how it looks, then export."""

    def __init__(self, recordings, current: int = 0, frame: int = 0, folder: Path | None = None,
                 speed: float = 1.0, window_s: float = 10.0, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Export replay as video"))
        self.recs = list(recordings)
        self.folder = default_dir(folder)
        self.window_s = window_s
        self._frame = frame
        self._path_edited = False

        self.rec_box = QComboBox()
        for r in self.recs:
            self.rec_box.addItem(r.label)
        self.rec_box.setCurrentIndex(max(0, min(current, len(self.recs) - 1)))
        self.rec_box.currentIndexChanged.connect(self._rec_changed)

        self.first = QSpinBox()
        self.last = QSpinBox()
        for s in (self.first, self.last):
            s.setMinimum(1)
            s.valueChanged.connect(self._update_info)
        all_b = QPushButton(tr("All"))
        all_b.setToolTip(tr("Whole recording"))
        all_b.clicked.connect(self._range_all)
        here_b = QPushButton(tr("From the current frame"))
        here_b.setToolTip(tr("Start at the frame shown in the animation"))
        here_b.clicked.connect(lambda: self.first.setValue(self._frame + 1))
        rng = QHBoxLayout()
        rng.addWidget(self.first)
        rng.addWidget(QLabel(tr("to")))
        rng.addWidget(self.last)
        rng.addWidget(all_b)
        rng.addWidget(here_b)
        rng.addStretch(1)

        self.speed = QComboBox()
        for x in SPEEDS:
            self.speed.addItem(f"{x:g}×" + (tr("  (real time)") if x == 1 else ""), x)
        self.speed.setCurrentIndex(SPEEDS.index(speed) if speed in SPEEDS else SPEEDS.index(1.0))
        self.speed.setToolTip(tr("Playback speed of the file. Above 60 frames per second of output,\n"
                              "frames are skipped instead of raising the frame rate."))
        self.speed.currentIndexChanged.connect(self._update_info)
        self.scale = QComboBox()
        for x in SCALES:
            self.scale.addItem(f"{x:g}×", x)
        self.scale.setToolTip(tr("Size relative to the recorded image (the animation keeps the ROI at\n"
                              "half resolution: 2× gives back about the original ROI size)."))
        self.scale.currentIndexChanged.connect(self._update_info)

        self.overlay = QCheckBox(tr("Detection drawn on top (surface, walls, dots, CM)"))
        self.caption = QCheckBox(tr("Caption line (run, frame, time, CM)"))
        self.traces = QCheckBox(tr("CM X and CM Y traces under the frame ({window_s:g} s window)").format(window_s=window_s))
        for c in (self.overlay, self.caption, self.traces):
            c.setChecked(True)
            c.toggled.connect(self._update_info)
        s = _settings()
        for c, key in ((self.overlay, "overlay"), (self.caption, "caption"), (self.traces, "traces")):
            c.setChecked(s.value(f"export/{key}", True, bool))
        si = s.value("export/scale", 0, int)
        self.scale.setCurrentIndex(si if 0 <= si < len(SCALES) else 0)

        self.path = QLineEdit()
        self.path.textEdited.connect(lambda _t: setattr(self, "_path_edited", True))
        browse = QPushButton(tr("Browse…"))
        browse.clicked.connect(self._browse)
        ph = QHBoxLayout()
        ph.addWidget(self.path, 1)
        ph.addWidget(browse)

        self.info = QLabel()
        self.info.setObjectName("hint")
        self.info.setWordWrap(True)

        form = QFormLayout(self)
        form.addRow(tr("Recording"), self.rec_box)
        form.addRow(tr("Frames"), rng)
        form.addRow(tr("Speed"), self.speed)
        form.addRow(tr("Size"), self.scale)
        form.addRow(tr("Show"), self.overlay)
        form.addRow("", self.caption)
        form.addRow("", self.traces)
        form.addRow(tr("File"), ph)
        form.addRow("", self.info)
        bb = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.png_button = bb.addButton(tr("Save current frame as PNG"), QDialogButtonBox.ActionRole)
        self.png_button.clicked.connect(self._save_png)
        self.export_button = bb.addButton(tr("Export"), QDialogButtonBox.AcceptRole)
        bb.accepted.connect(self._export)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.output: Path | None = None
        self._rec_changed(self.rec_box.currentIndex(), keep_frame=True)

    # ------------------------------------------------------------ state
    def rec(self):
        i = self.rec_box.currentIndex()
        return self.recs[i] if 0 <= i < len(self.recs) else None

    def options(self) -> ExportOptions:
        return ExportOptions(first=self.first.value() - 1, last=self.last.value() - 1,
                             speed=self.speed.currentData(), scale=self.scale.currentData(),
                             overlay=self.overlay.isChecked(), caption=self.caption.isChecked(),
                             traces=self.traces.isChecked(), window_s=self.window_s)

    def _rec_changed(self, _i, keep_frame: bool = False):
        rec = self.rec()
        n = max(1, rec.count if rec else 1)
        for s in (self.first, self.last):
            s.setMaximum(n)
        self.first.setValue(1)
        self.last.setValue(n)
        if not keep_frame:
            self._frame = 0
        self._frame = min(self._frame, n - 1)
        if not self._path_edited and rec is not None:
            self.path.setText(str(self.folder / f"{_safe(rec.label)}_replay.mp4"))
        self._update_info()

    def _range_all(self):
        self.first.setValue(1)
        self.last.setValue(self.last.maximum())

    def _update_info(self, *_):
        rec = self.rec()
        if rec is None or not rec.count:
            self.info.setText(tr("This recording has no frames."))
            self.export_button.setEnabled(False)
            return
        if self.last.value() < self.first.value():
            self.info.setText(tr("The last frame comes before the first one."))
            self.export_button.setEnabled(False)
            return
        o = self.options()
        idx = frame_indices(rec.count, o, rec.fps)
        step, fps = frame_step_and_fps(rec.fps, o.speed)
        f = rec.frame(0)
        size = ""
        if f is not None:
            from .export import CAPTION_H, _even
            ih, iw = f["image"].shape[:2]
            w = _even(iw * o.scale)
            h = int(round(ih * w / iw)) + (CAPTION_H if o.caption else 0) \
                + (2 * max(80, int(round(w * 0.18))) if o.traces else 0)
            size = tr("{w} × {even} px, ").format(w=w, even=_even(h))
        skip = tr(", 1 frame in {step}").format(step=step) if step > 1 else ""
        running = "" if rec.finished else tr("  The video is still being processed: only the frames recorded so far.")
        self.info.setText(tr("{len} frames → {v:.1f} s of video ({size}{fps:.3g} fps{skip}).{running}").format(len=len(idx), v=len(idx) / fps, size=size, fps=fps, skip=skip, running=running))
        self.export_button.setEnabled(True)

    def _browse(self):
        p, _ = QFileDialog.getSaveFileName(self, tr("Export replay as"), self.path.text(),
                                           tr("MP4 video (*.mp4);;AVI video (*.avi)"))
        if p:
            self.path.setText(p)
            self._path_edited = True

    def _remember(self, path: Path):
        s = _settings()
        s.setValue("export/dir", str(path.parent))
        s.setValue("export/overlay", self.overlay.isChecked())
        s.setValue("export/caption", self.caption.isChecked())
        s.setValue("export/traces", self.traces.isChecked())
        s.setValue("export/scale", self.scale.currentIndex())

    # ------------------------------------------------------------ actions
    def _target(self, suffixes=(".mp4", ".avi"), default=".mp4") -> Path | None:
        t = self.path.text().strip()
        if not t:
            return None
        p = Path(t)
        if p.suffix.lower() not in suffixes:
            p = p.with_suffix(default)
        return p

    def _confirm_overwrite(self, p: Path) -> bool:
        if not p.exists():
            return True
        return QMessageBox.question(self, tr("Export"), tr("{name} already exists. Replace it?").format(name=p.name)) == QMessageBox.Yes

    def _export(self):
        rec, p = self.rec(), self._target()
        if rec is None or p is None or not self._confirm_overwrite(p):
            return
        o = self.options()
        total = len(frame_indices(rec.count, o, rec.fps))
        dlg = QProgressDialog(tr("Exporting the replay…"), tr("Cancel"), 0, total, self)
        dlg.setWindowTitle(tr("Export"))
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(300)

        def progress(done, n):
            dlg.setValue(done)
            QApplication.processEvents()
            return not dlg.wasCanceled()

        try:
            n = export_recording(rec, p, o, progress)
        except Exception as e:                       # noqa: BLE001 — shown to the user
            dlg.close()
            QMessageBox.warning(self, tr("Export"), tr("The export failed:\n{e}").format(e=e))
            return
        dlg.close()
        if n == 0:                                   # cancelled
            return
        self._remember(p)
        self.output = p
        self.accept()

    def _save_png(self):
        rec = self.rec()
        if rec is None or not rec.count:
            return
        i = min(self._frame, rec.count - 1)
        k = rec.k[i]
        start = str(self.folder / f"{_safe(rec.label)}_frame{k:05d}.png")
        p, _ = QFileDialog.getSaveFileName(self, tr("Save frame as"), start, tr("PNG image (*.png)"))
        if not p:
            return
        img = render_one(rec, i, self.options())
        if img is None or not img.save(p):
            QMessageBox.warning(self, tr("Export"), tr("The frame could not be saved."))
            return
        self._remember(Path(p))
        self.output = Path(p)
        self.accept()
