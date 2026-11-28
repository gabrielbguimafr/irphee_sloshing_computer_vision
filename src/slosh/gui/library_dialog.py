"""Configuration library: every saved configuration, to pick one.

Lists the ``.toml`` of the library folder (default ``configs/`` of slosh,
changeable here), plus the configurations of the open experiment folder and
the recently used ones, with what tells them apart: description, depth,
filter, runs and videos found, calibration, date. From here a configuration
is opened (Configuration page), used (Processing), duplicated for another
depth or setup, imported from a MATLAB parameter file, or moved to the
recycle bin.
"""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QFile, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from .. import library as L
from .validators import DecimalSpinBox, esc

COLUMNS = ["Name", "Description", "Depth", "Runs (videos)", "Filter", "Calibration", "Modified", "Where"]


class LibraryDialog(QDialog):
    open_requested = Signal(object)      # Path: open in the Configuration page
    use_requested = Signal(object)       # Path: use in Processing

    def __init__(self, folder: Path | None = None, extra=None, current: Path | None = None, parent=None):
        """``extra``: other files to list besides the library folder; None = the
        configurations offered elsewhere (open folder, recent ones)."""
        super().__init__(parent)
        from .processing import config_candidates, library_folder
        self.setWindowTitle("Configuration library")
        self.resize(1100, 560)
        self.extra_folder = folder               # the open experiment folder
        self.extra = list(config_candidates(folder) if extra is None else extra)
        self.current = Path(current) if current else None
        self._library = library_folder()

        top = QHBoxLayout()
        self.folder_label = QLabel()
        self.folder_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        change = QPushButton("Change…")
        change.setToolTip("Use another folder as the library (e.g. a shared drive); slosh remembers it")
        change.clicked.connect(self._change_folder)
        reveal = QPushButton("Show in file explorer")
        reveal.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._library))))
        top.addWidget(QLabel("Library folder:"))
        top.addWidget(self.folder_label, 1)
        top.addWidget(change)
        top.addWidget(reveal)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by name, description, depth, filter…")
        self.search.setClearButtonEnabled(True)
        self.search.setMaxLength(200)
        self.search.textChanged.connect(self._filter)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(len(COLUMNS))
        self.tree.setHeaderLabels(COLUMNS)
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSortingEnabled(True)
        self.tree.setSelectionMode(QTreeWidget.SingleSelection)
        hdr = self.tree.header()
        hdr.setSectionResizeMode(QHeaderView.Interactive)
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        self.tree.itemSelectionChanged.connect(self._selection_changed)
        self.tree.itemDoubleClicked.connect(lambda *_: self._open())

        self.details = QLabel(" ")
        self.details.setWordWrap(True)
        self.details.setObjectName("mutedText")
        self.details.setTextInteractionFlags(Qt.TextSelectableByMouse)

        self.open_button = QPushButton("Open")
        self.open_button.setToolTip("Open it in the Configuration page (double-click does the same)")
        self.open_button.clicked.connect(self._open)
        self.use_button = QPushButton("Use in Processing")
        self.use_button.setObjectName("primary")
        self.use_button.clicked.connect(self._use)
        self.dup_button = QPushButton("Duplicate…")
        self.dup_button.setToolTip("A new configuration from this one: same setup, new name (e.g. another depth)")
        self.dup_button.clicked.connect(self._duplicate)
        imp = QPushButton("Import MATLAB parameters…")
        imp.setToolTip('Make configurations from MATLAB parameter files (BLOCK 0 of V12, e.g. "064 1150 DADOS.txt")')
        imp.clicked.connect(self._import)
        self.trash_button = QPushButton("Move to recycle bin")
        self.trash_button.clicked.connect(self._trash)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        self.help_button = QPushButton("?")
        self.help_button.setFixedWidth(32)
        self.help_button.setToolTip("Help on the configuration library: opens the manual at its section")
        self.help_button.clicked.connect(self._help)
        buttons = QHBoxLayout()
        for b in (self.open_button, self.use_button, self.dup_button, imp, self.trash_button):
            buttons.addWidget(b)
        buttons.addStretch(1)
        buttons.addWidget(self.help_button)
        buttons.addWidget(close)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.search)
        lay.addWidget(self.tree, 1)
        lay.addWidget(self.details)
        lay.addLayout(buttons)
        self.refresh()

    # ------------------------------------------------------------ list
    def _help(self):
        from .manual import open_manual
        open_manual(self, "library")

    def refresh(self, select: Path | None = None):
        self.folder_label.setText(str(self._library))
        infos = L.scan([self._library], extra=self.extra)
        self.infos = {str(i.path.resolve()): i for i in infos}
        self.tree.setSortingEnabled(False)
        self.tree.clear()
        lib = self._library.resolve()
        warn = QColor(210, 120, 40)
        for i in infos:
            where = "library" if i.path.resolve().parent == lib else (
                "experiment folder" if self.extra_folder and i.path.resolve().parent in
                (Path(self.extra_folder).resolve(), Path(self.extra_folder).resolve().parent) else "recent")
            cal = {"slosh": "slosh", "MATLAB": "MATLAB"}.get(i.calibration, "none")
            row = [i.name, i.description if i.ok else f"cannot be read: {i.error}",
                   f"{i.depth_mm:g} mm" if i.depth_mm else "", f"{i.n_runs} ({i.n_videos})" if i.ok else "",
                   i.filter_mode, cal if i.ok else "", L.age(i), where]
            it = QTreeWidgetItem(row)
            it.setData(0, Qt.UserRole, str(i.path))
            it.setData(2, Qt.UserRole, i.depth_mm or 0.0)
            it.setToolTip(0, str(i.path))
            for c in range(len(COLUMNS)):
                it.setToolTip(c, f"{i.path}\n{i.summary()}")
            if not i.ok:
                it.setForeground(1, warn)
            elif i.n_videos < i.n_runs:
                it.setForeground(3, warn)
            if cal == "none" and i.ok:
                it.setForeground(5, warn)
            if self.current is not None and i.path.resolve() == self.current.resolve():
                f = it.font(0)
                f.setBold(True)
                it.setFont(0, f)
            self.tree.addTopLevelItem(it)
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(0, Qt.AscendingOrder)
        for c in (0, 2, 3, 4, 5, 6, 7):
            self.tree.resizeColumnToContents(c)
        target = select or self.current
        if target is not None:
            for k in range(self.tree.topLevelItemCount()):
                it = self.tree.topLevelItem(k)
                if Path(it.data(0, Qt.UserRole)).resolve() == Path(target).resolve():
                    self.tree.setCurrentItem(it)
                    break
        self._filter(self.search.text())
        self._selection_changed()

    def _filter(self, text: str):
        t = text.strip().lower()
        for k in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(k)
            hay = " ".join(it.text(c) for c in range(len(COLUMNS))).lower()
            it.setHidden(bool(t) and t not in hay)

    def selected(self) -> Path | None:
        it = self.tree.currentItem()
        return Path(it.data(0, Qt.UserRole)) if it is not None and not it.isHidden() else None

    def _info(self, path: Path | None):
        return self.infos.get(str(path.resolve())) if path is not None else None

    def _selection_changed(self):
        p = self.selected()
        i = self._info(p)
        ok = i is not None and i.ok
        for b in (self.open_button, self.dup_button, self.trash_button):
            b.setEnabled(p is not None)
        self.use_button.setEnabled(ok)
        self.dup_button.setEnabled(ok)
        if i is None:
            self.details.setText("Choose a configuration.")
        else:
            self.details.setText(f"{i.path}  —  {i.summary()}"
                                 + (f"  ·  width {i.width_mm:g} mm · decoder {i.decoder}" if i.ok else ""))

    # ------------------------------------------------------------ actions
    def _open(self):
        p = self.selected()
        if p is not None:
            self.open_requested.emit(p)
            self.accept()

    def _use(self):
        p = self.selected()
        if p is not None:
            self.use_requested.emit(p)
            self.accept()

    def _change_folder(self):
        from .processing import set_library_folder
        d = QFileDialog.getExistingDirectory(self, "Library folder", str(self._library))
        if d:
            self._library = Path(d)
            set_library_folder(self._library)
            self.refresh()

    def _duplicate(self):
        src = self.selected()
        i = self._info(src)
        if i is None or not i.ok:
            return
        dlg = DuplicateDialog(i, self._library, self)
        if not dlg.exec():
            return
        try:
            out = L.duplicate(src, dlg.target(), dlg.name.text().strip(), dlg.description.text().strip(),
                              dlg.depth.value() if dlg.change_depth.isChecked() else None)
        except Exception as e:  # noqa: BLE001 — shown to the user
            QMessageBox.warning(self, "Duplicate", str(e))
            return
        self.refresh(select=out)
        if dlg.change_depth.isChecked():
            QMessageBox.information(self, "Duplicate",
                                    f"{out.name} was created for {dlg.depth.value():g} mm.\n\nCheck the ROIs, the "
                                    "video pattern and the runs on the Configuration page, then calibrate it "
                                    "(another depth changes y_ref, the walls and the scale).")

    def _import(self):
        from ..matlab_params import import_matlab_params
        files, _ = QFileDialog.getOpenFileNames(self, "MATLAB parameter files",
                                                str(self.extra_folder or self._library),
                                                "Text (*.txt *.m);;All files (*)")
        if not files:
            return
        report, last = [], None
        for f in files:
            f = Path(f)
            nums = re.findall(r"\d+", f.stem)
            stem = f"{nums[0]}_{nums[1].ljust(4, '0')}" if len(nums) > 1 else L.safe_file_name(f.stem)
            out = self._library / f"{stem}.toml"
            if out.exists():
                ans = QMessageBox.question(self, "Import", f"{out.name} already exists in the library. Replace it?")
                if ans != QMessageBox.Yes:
                    continue
                out.unlink()
            try:
                path, notes = import_matlab_params(f, out, experiment=f.parent)
                last = path
                report.append(f"<b>{esc(f.name)}</b> → {esc(path.name)}<ul>"
                              + "".join(f"<li>{esc(n)}</li>" for n in notes) + "</ul>")
            except Exception as e:  # noqa: BLE001
                report.append(f"<b>{esc(f.name)}</b>: FAILED — {esc(e)}")
        self.refresh(select=last)
        if report:
            box = QMessageBox(QMessageBox.Information, "Import MATLAB parameters", "Imported:", parent=self)
            box.setTextFormat(Qt.RichText)
            box.setText("<br>".join(report) + "<br>Check each one on the Configuration page before processing.")
            box.exec()

    def _trash(self):
        p = self.selected()
        if p is None:
            return
        ans = QMessageBox.question(self, "Move to recycle bin",
                                   f"Move {p.name} to the recycle bin?\n\n{p}\n\nIts results and calibration are not "
                                   "touched. It can be restored from the recycle bin.")
        if ans != QMessageBox.Yes:
            return
        if not QFile.moveToTrash(str(p)):
            QMessageBox.warning(self, "Move to recycle bin", f"{p.name} could not be moved to the recycle bin.")
            return
        self.extra = [x for x in self.extra if Path(x).resolve() != p.resolve()]
        self.refresh()


class DuplicateDialog(QDialog):
    """Name, description and (optionally) another depth for the copy."""

    def __init__(self, info: L.ConfigInfo, library: Path, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Duplicate {info.name}")
        self.library = library
        self.name = QLineEdit(f"{info.name}_copy")
        self.description = QLineEdit(info.description)
        self.change_depth = QCheckBox("Another water depth")
        self.depth = DecimalSpinBox()
        self.depth.setRange(1, 10000)
        self.depth.setDecimals(1)
        self.depth.setSuffix(" mm")
        self.depth.setValue(info.depth_mm or 400.0)
        self.depth.setEnabled(False)
        self.change_depth.toggled.connect(self.depth.setEnabled)
        self.file_label = QLabel()
        self.file_label.setObjectName("mutedText")
        self.name.textChanged.connect(self._update)
        f = QFormLayout(self)
        f.addRow("Name", self.name)
        f.addRow("Description", self.description)
        h = QHBoxLayout()
        h.addWidget(self.change_depth)
        h.addWidget(self.depth, 1)
        f.addRow("", h)
        f.addRow("File", self.file_label)
        note = QLabel("The copy keeps the setup (ROIs, detection, runs) and gets its own results folder. "
                      "At the same depth it keeps the calibration; at another depth it must be calibrated.")
        note.setWordWrap(True)
        note.setObjectName("mutedText")
        f.addRow(note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)
        self._update()

    def target(self) -> Path:
        return self.library / f"{L.safe_file_name(self.name.text())}.toml"

    def _update(self, *_):
        t = self.target()
        self.file_label.setText(str(t) + ("   (already exists)" if t.exists() else ""))

    def _accept(self):
        if not self.name.text().strip():
            return
        if self.target().exists():
            QMessageBox.warning(self, "Duplicate", f"{self.target().name} already exists: choose another name.")
            return
        self.accept()
