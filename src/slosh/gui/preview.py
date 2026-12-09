"""Preview panel for the item selected on the home page.

Reading (``read_preview``) uses no Qt and runs on a ``QThreadPool`` thread;
the panel only builds the display when the result arrives, discarding answers
that belong to an older selection.
"""

from __future__ import annotations

from ..i18n import tr

from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QImage, QPixmap
from PySide6.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .scan import CATEGORIES, Entry, human_size, list_folder

MAX_FRAME_WIDTH = 960      # px of the video thumbnail
MAX_TEXT_LINES = 60
MAX_LINE_CHARS = 240


# =========================================================================
# reading (no Qt, runs on a worker thread)
# =========================================================================
def _duration(sec: float) -> str:
    if not np.isfinite(sec) or sec <= 0:
        return "—"
    m, s = divmod(sec, 60)
    return tr("{int} min {s:04.1f} s").format(int=int(m), s=s) if m else f"{s:.1f} s"


def _video(p: Path, omega) -> dict:
    import cv2

    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        return {"error": tr("OpenCV could not open this video (unsupported codec?).")}
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or float("nan")
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        cc = int(cap.get(cv2.CAP_PROP_FOURCC))
        codec = "".join(chr((cc >> 8 * i) & 0xFF) for i in range(4)).strip() or "—"
        ok, frame = cap.read()
    finally:
        cap.release()

    img = None
    if ok and frame is not None:
        scale = min(1.0, MAX_FRAME_WIDTH / frame.shape[1])
        if scale < 1:
            frame = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        img = np.ascontiguousarray(frame[..., ::-1])  # BGR -> RGB

    fields = [
        (tr("Resolution"), tr("{w} × {h} px").format(w=w, h=h)),
        (tr("Frame rate"), tr("{fps:.2f} fps").format(fps=fps) if np.isfinite(fps) else "—"),
        ("Frames", f"{n:,}"),
        ("Duration", _duration(n / fps if fps else float("nan"))),
        ("Codec", codec),
    ]
    if omega is not None:
        fields.append(("Frequency", f"Ω = {omega:.3f}"))
    return {"image": img, "fields": fields, "caption": tr("First frame of the video")}


def _calibration(p: Path) -> dict:
    from scipy.io import loadmat

    S = loadmat(p)

    def v(k):
        if k not in S or np.asarray(S[k]).size == 0:
            return None
        return float(np.asarray(S[k]).ravel()[0])

    fields = []
    if p.name == "offsets_paredes.mat":
        L, R = v("offset_L_px"), v("offset_R_px")
        if L is not None and R is not None:
            fields += [
                (tr("Left wall"), tr("{L:+.0f} px from the centre").format(L=L)),
                (tr("Right wall"), tr("{R:+.0f} px from the centre").format(R=R)),
                (tr("Distance between walls"), tr("{v:.0f} px").format(v=R - L)),
            ]
        tl = S.get("tpl_paredes_L")
        if tl is not None and np.asarray(tl).size:
            fields.append((tr("Dot templates"), "×".join(map(str, np.asarray(tl).shape)) + " px"))
        note = tr("Produced by the 4 clicks of the interactive calibration: both inner walls and both dots.")
    else:
        yref, cen, px = v("y_ref_local"), v("ref_centro_global"), v("px_to_mm_calib")
        if yref is not None:
            fields.append((tr("Still-water line"), tr("row {yref:.0f} of the ROI").format(yref=yref)))
        if cen is not None:
            fields.append((tr("Tank centre at rest"), tr("column {cen:.1f}").format(cen=cen)))
        if px is not None:
            fields.append((tr("Scale"), tr("{px:.6f} mm/px").format(px=px)))
        # wall distance implied by this scale (same folder), if available
        walls = p.with_name("offsets_paredes.mat")
        if px is not None and walls.is_file():
            P = loadmat(walls)
            try:
                width = float(np.ravel(P["offset_R_px"])[0] - np.ravel(P["offset_L_px"])[0])
                fields.append((tr("Wall distance at this scale"), tr("{v:.1f} mm").format(v=width * px)))
            except (KeyError, IndexError):
                pass
        if all(k in S for k in ("cal_y_dot_min", "cal_y_dot_max")):
            fields.append((tr("Dot ROI (y)"), tr("{v:.0f} – {v2:.0f} px").format(v=v('cal_y_dot_min'), v2=v('cal_y_dot_max'))))
        enh = v("cal_usar_realce_dot")
        fields.append((tr("Dot enhancement"), tr("not recorded") if enh is None else ("yes" if enh else "no")))
        note = tr("Produced from the free-decay video, with the liquid at rest.")
    return {"fields": fields, "text": note}


def _generic_mat(p: Path) -> dict:
    from scipy.io import whosmat

    try:
        vs = whosmat(p)
    except Exception as e:  # noqa: BLE001 (e.g. v7.3/HDF5 .mat)
        return {"error": tr("Could not read the variables: {e}").format(e=e)}
    lines = [f"{n:<28s} {'×'.join(map(str, s)):>14s}  {c}" for n, s, c in vs]
    return {"fields": [("Variables", str(len(vs)))], "text": "\n".join(lines), "mono": True}


def _npz(p: Path) -> dict:
    with np.load(p, allow_pickle=False) as z:
        lines = []
        for k in z.files:
            a = z[k]
            shape = "scalar" if a.ndim == 0 else "×".join(map(str, a.shape))
            lines.append(f"{k:<20s} {shape:>14s}  {a.dtype}")
    return {"fields": [("Arrays", str(len(lines)))], "text": "\n".join(lines), "mono": True}


def _text(p: Path, count_columns: bool) -> dict:
    lines, n_lines, n_cols = [], 0, None
    with open(p, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if n_lines < MAX_TEXT_LINES:
                s = line.rstrip("\n")
                lines.append(s if len(s) <= MAX_LINE_CHARS else s[:MAX_LINE_CHARS] + " …")
            if count_columns and n_cols is None and line.strip():
                n_cols = len(line.split())
            n_lines += 1
    fields = [("Lines", f"{n_lines:,}")]
    if count_columns and n_cols is not None:
        fields.append(("Columns", str(n_cols)))
        if p.name.startswith(("eta_profile_", "dados_eta_perfil_")):
            fields.append((tr("Content"), tr("η(x, t): rows = position x, columns = frames")))
    if n_lines > MAX_TEXT_LINES:
        lines.append(tr("… ({v} more lines)").format(v=n_lines - MAX_TEXT_LINES))
    return {"fields": fields, "text": "\n".join(lines), "mono": True}


def _table(p: Path) -> dict:
    """A .csv / .xlsx: what the Results page will read (columns, first rows)."""
    from .tables import TableError, read_table
    try:
        tables = read_table(p)
    except TableError as e:
        return {"fields": [(tr("Table"), tr("cannot be read"))], "text": str(e)}
    fields = [("Sheets", str(len(tables)))] if len(tables) > 1 else []
    lines = []
    for t in tables[:4]:
        fields.append((t.sheet or tr("Table"), tr("{len:,} rows × {len2} columns").format(len=len(t.data), len2=len(t.columns))))
        lines.append(f"{t.name}:  " + " | ".join(t.columns))
        for row in t.data[:12]:
            lines.append("   " + "  ".join("—" if v != v else f"{v:.6g}" for v in row))
        if len(t.data) > 12:
            lines.append(tr("   … ({v} more rows)").format(v=len(t.data) - 12))
        lines.append("")
    lines.append(tr("Show in Results to plot it alone or over a response curve / time series."))
    return {"fields": fields, "text": "\n".join(lines), "mono": True}


def _folder(p: Path) -> dict:
    items = list_folder(p)
    count = {c: 0 for c in CATEGORIES}
    for it in items:
        count[it.category] += 1
    fields = [(tr(c), str(n)) for c, n in count.items() if n]
    return {"fields": fields or [(tr("Content"), tr("empty folder"))],
            "text": tr("Double-click to open the folder.")}


def read_preview(entry: Entry) -> dict:
    """Information used to display the item. Never raises: returns {'error': ...}."""
    p = entry.path
    try:
        if entry.kind == "folder":
            return _folder(p)
        if entry.kind.startswith("video"):
            return _video(p, entry.omega)
        if entry.kind == "image":
            return {"image_file": str(p)}
        if entry.kind == "calibration":
            return _calibration(p)
        if p.suffix.lower() == ".mat":
            return _generic_mat(p)
        if p.suffix.lower() == ".npz":
            return _npz(p)
        if p.suffix.lower() == ".dat":
            return _text(p, count_columns=True)
        if entry.kind == "table":
            return _table(p)
        if entry.kind in ("config", "text"):
            return _text(p, count_columns=False)
        return {"text": tr("No preview for this type of file.")}
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}


# =========================================================================
# widgets
# =========================================================================
class _Signals(QObject):
    ready = Signal(int, object)


class _Task(QRunnable):
    def __init__(self, ident: int, entry: Entry, signals: _Signals):
        super().__init__()
        self.ident, self.entry, self.signals = ident, entry, signals

    def run(self):
        self.signals.ready.emit(self.ident, read_preview(self.entry))


class ScaledImage(QLabel):
    """QLabel that rescales its image to fit, keeping the aspect ratio."""

    def __init__(self):
        super().__init__()
        self._orig: QPixmap | None = None
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setMinimumHeight(120)

    def set_image(self, pix: QPixmap | None):
        self._orig = pix
        self._refresh()

    def resizeEvent(self, ev):  # noqa: N802 (Qt API)
        super().resizeEvent(ev)
        self._refresh()

    def _refresh(self):
        if self._orig is None or self._orig.isNull():
            self.clear()
            return
        self.setPixmap(self._orig.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))


PLOTTABLE_KINDS = ("dat_series", "dat_response", "dat", "folder", "table")


class PreviewPanel(QWidget):
    results_requested = Signal(object)   # Path of a .dat file or of a folder

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ident = 0
        self._entry: Entry | None = None
        self._signals = _Signals()
        self._signals.ready.connect(self._receive)
        self._pool = QThreadPool.globalInstance()

        self.title = QLabel()
        self.title.setObjectName("previewTitle")
        self.title.setWordWrap(True)
        self.subtitle = QLabel()
        self.subtitle.setObjectName("previewSubtitle")

        self.stack = QStackedWidget()
        empty = QLabel(tr("Select a file to see its details."))
        empty.setAlignment(Qt.AlignCenter)
        empty.setObjectName("mutedText")
        self.stack.addWidget(empty)

        det = QWidget()
        dl = QVBoxLayout(det)
        dl.setContentsMargins(0, 0, 0, 0)
        self.image = ScaledImage()
        self.caption = QLabel()
        self.caption.setObjectName("mutedText")
        self.caption.setAlignment(Qt.AlignCenter)
        self.form = QFormLayout()
        self.form.setLabelAlignment(Qt.AlignRight)
        self.note = QLabel()          # short remark (does not take the text box)
        self.note.setObjectName("mutedText")
        self.note.setWordWrap(True)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.NoWrap)
        dl.addWidget(self.image, 3)
        dl.addWidget(self.caption)
        dl.addLayout(self.form)
        dl.addWidget(self.note)
        dl.addWidget(self.text, 2)
        dl.addStretch(0)
        self.stack.addWidget(det)

        self.open_button = QPushButton(tr("Open with the default program"))
        self.open_button.clicked.connect(self._open_external)
        self.open_button.setEnabled(False)
        self.results_button = QPushButton(tr("Show in Results"))
        self.results_button.setToolTip(tr("Plot this .dat file / the .dat files of this folder on the Results page"))
        self.results_button.clicked.connect(lambda: self._entry and self.results_requested.emit(self._entry.path))
        self.results_button.setVisible(False)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.results_button)
        buttons.addWidget(self.open_button)

        lay = QVBoxLayout(self)
        lay.addWidget(self.title)
        lay.addWidget(self.subtitle)
        lay.addWidget(self.stack, 1)
        lay.addLayout(buttons)
        self.clear()

    # ------------------------------------------------------------------
    def clear(self):
        self._ident += 1
        self._entry = None
        self.title.setText(tr("Preview"))
        self.subtitle.setText("")
        self.stack.setCurrentIndex(0)
        self.open_button.setEnabled(False)
        self.results_button.setVisible(False)

    def show_entry(self, entry: Entry):
        self._ident += 1
        self._entry = entry
        self.results_button.setVisible(entry.kind in PLOTTABLE_KINDS)
        self.title.setText(entry.name)
        info = [entry.label]
        if entry.size is not None:
            info.append(human_size(entry.size))
        self.subtitle.setText(" · ".join(info) + tr(" · loading…"))
        self.open_button.setEnabled(not entry.is_folder)
        self._pool.start(_Task(self._ident, entry, self._signals))

    def _receive(self, ident: int, data: dict):
        if ident != self._ident or self._entry is None:
            return  # answer to an older selection
        self.subtitle.setText(self.subtitle.text().replace(" · loading…", ""))
        self._clear_form()

        pix = None
        if data.get("image") is not None:
            a = data["image"]
            qimg = QImage(a.data, a.shape[1], a.shape[0], 3 * a.shape[1], QImage.Format_RGB888).copy()
            pix = QPixmap.fromImage(qimg)
        elif data.get("image_file"):
            pix = QPixmap(data["image_file"])
            if not pix.isNull():
                self.form.addRow(tr("Size:"), QLabel(tr("{width} × {height} px").format(width=pix.width(), height=pix.height())))
        self.image.set_image(pix)
        self.image.setVisible(pix is not None)
        self.caption.setText(data.get("caption", ""))
        self.caption.setVisible(bool(data.get("caption")) and pix is not None)

        if "error" in data:
            lbl = QLabel(data["error"])
            lbl.setWordWrap(True)
            lbl.setObjectName("errorText")
            self.form.addRow(lbl)
        for key, value in data.get("fields", []):
            v = QLabel(value)
            v.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.form.addRow(f"{key}:", v)

        txt = data.get("text")
        short = bool(txt) and not data.get("mono") and "\n" not in txt and len(txt) < 300
        self.note.setText(txt if short else "")
        self.note.setVisible(short)
        if short:
            txt = None
        self.text.setVisible(bool(txt))
        # without the text box, an elastic space keeps the form at the top
        self._set_elastic_bottom(not txt and pix is None)
        if txt:
            f = QFont("Consolas" if data.get("mono") else self.font().family())
            f.setStyleHint(QFont.Monospace if data.get("mono") else QFont.AnyStyle)
            self.text.setFont(f)
            self.text.setPlainText(txt)
            self.text.setLineWrapMode(QPlainTextEdit.NoWrap if data.get("mono") else QPlainTextEdit.WidgetWidth)
        self.stack.setCurrentIndex(1)

    def _set_elastic_bottom(self, on: bool):
        lay = self.stack.widget(1).layout()
        lay.setStretch(lay.count() - 1, 1 if on else 0)

    def _clear_form(self):
        while self.form.rowCount():
            self.form.removeRow(0)

    def _open_external(self):
        if self._entry is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._entry.path)))
