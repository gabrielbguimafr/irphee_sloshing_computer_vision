"""Home → *Process these videos*: choose the configuration, and see where its results go.

For each configuration whose videos are in the folder: the file, the videos,
the depth, the number of runs and, above all, **where the results go** (the
data folder and the figures folder, and whether they come from the file or
were chosen in the interface) with how many runs already have results there.
*Results folder…* changes it (the same per-configuration choice as on the
Processing page); *Open in Processing* uses the selected configuration.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QToolButton,
    QVBoxLayout,
)

from ..config import load_config
from ..filenames import series_freqs
from .processing import output_override, set_output_override


def describe(path: Path) -> dict:
    """What the dialog shows for one configuration (no Qt)."""
    out = {"path": Path(path), "error": ""}
    try:
        cfg = load_config(path)
    except Exception as e:  # noqa: BLE001 — shown in the dialog
        out["error"] = f"{type(e).__name__}: {e}"
        return out
    ov = output_override(Path(path))
    if ov is not None:
        cfg.set_output_folder(ov)
    codes = [r.freq for r in cfg.runs]
    try:
        done = set(series_freqs(cfg.output_data, "cm_x")) if cfg.output_data.is_dir() else set()
    except OSError:
        done = set()
    out.update(
        name=cfg.name, videos=str(cfg.runs[0].video.parent / Path(cfg.video_pattern).name) if cfg.runs
        else cfg.video_pattern, depth=cfg.water_depth_mm, n_runs=len(codes),
        n_found=sum(r.video.is_file() for r in cfg.runs), data=cfg.output_data,
        figures=cfg.output_figures if cfg.save_figures else None, override=ov,
        n_done=len(done.intersection(codes)), data_exists=cfg.output_data.is_dir(), codes=codes,
        done=sorted(done.intersection(codes)),
        found=[r.freq for r in cfg.runs if r.video.is_file()])
    return out


def _path_label() -> QLabel:
    lab = QLabel("—")
    lab.setTextFormat(Qt.PlainText)
    lab.setWordWrap(True)
    lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return lab


class ProcessDialog(QDialog):
    def __init__(self, folder: Path, configs: list[Path], current: Path | None = None, parent=None,
                 requested=None, folder_codes=None, decays=None):
        """``requested``: the videos selected on Home (codes; empty = the whole folder);
        ``folder_codes``: every frequency video of the folder."""
        super().__init__(parent)
        self.requested = [str(c) for c in (requested or [])]
        self.folder_codes = [str(c) for c in (folder_codes or [])]
        self.decays = [Path(p).name for p in (decays or [])]     # selected free-decay videos: Damping page
        self.queued: list[str] = []      # videos ticked in the queue
        self.redo: list[str] = []        # … of which already processed (their results are replaced)
        self.action = "open"              # "open" in Processing | "add" the missing videos to the configuration
        self.missing: list[str] = []      # videos of the request (or of the folder) the configuration does not list
        self.setWindowTitle("Process these videos")
        self.setMinimumWidth(720)
        self.folder = Path(folder)
        self.configs = [Path(c) for c in configs]

        top = QLabel(f"Configuration{'s' if len(configs) > 1 else ''} using the videos of {self.folder.name}:"
                     if len(configs) > 1 else f"Configuration of the videos of {self.folder.name}:")
        self.list = QListWidget()
        self.list.setMaximumHeight(max(60, min(160, 28 * len(configs) + 8)))
        for c in self.configs:
            it = QListWidgetItem(f"{c.name}    —    {c.parent}")
            it.setToolTip(str(c))
            self.list.addItem(it)
        self.list.currentRowChanged.connect(self._show)

        box = QGroupBox("Where the results go")
        f = QFormLayout(box)
        self.data_label, self.figures_label, self.source_label, self.done_label = (_path_label() for _ in range(4))
        f.addRow("Data (.dat)", self.data_label)
        f.addRow("Figures", self.figures_label)
        f.addRow("", self.source_label)
        f.addRow("Already there", self.done_label)
        self.output_button = QToolButton()
        self.output_button.setText("Results folder…")
        self.output_button.setToolTip("Save the results of this configuration in another folder (data/ and figures/ "
                                      "are created inside); the videos and the .toml are not changed")
        self.output_button.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self.output_button)
        menu.addAction("Save the results in another folder…", self._choose_output)
        self.reset_action = menu.addAction("Save the results in the folders of the configuration file",
                                           lambda: self._set_output(None))
        self.output_button.setMenu(menu)
        f.addRow("", self.output_button)

        info = QGroupBox("Configuration")
        g = QFormLayout(info)
        self.file_label, self.videos_label, self.runs_label = (_path_label() for _ in range(3))
        g.addRow("File", self.file_label)
        g.addRow("Videos", self.videos_label)
        g.addRow("Runs", self.runs_label)

        vbox = QGroupBox("Videos")
        vl = QVBoxLayout(vbox)
        self.videos_info = _path_label()
        vl.addWidget(self.videos_info)
        self.add_button = QPushButton("Add to this configuration…")
        self.add_button.setToolTip("Opens the configuration with a row for each of these videos and the set-up "
                                   "guide at their time windows; then Processing")
        self.add_button.clicked.connect(self._add)
        vl.addWidget(self.add_button, 0, Qt.AlignLeft)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.ok_button = QPushButton("Open in Processing")
        self.ok_button.setDefault(True)
        self.buttons.addButton(self.ok_button, QDialogButtonBox.AcceptRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addWidget(top)
        lay.addWidget(self.list)
        lay.addWidget(vbox)
        lay.addWidget(box)
        lay.addWidget(info)
        lay.addWidget(self.buttons)
        row = next((i for i, c in enumerate(self.configs) if current is not None and _same(c, current)), 0)
        self.list.setCurrentRow(row)
        self._show(row)

    def selected(self) -> Path | None:
        i = self.list.currentRow()
        return self.configs[i] if 0 <= i < len(self.configs) else None

    def _show(self, i: int):
        if not 0 <= i < len(self.configs):
            return
        d = describe(self.configs[i])
        self.file_label.setText(str(d["path"]))
        if d["error"]:
            for lab in (self.data_label, self.figures_label, self.source_label, self.done_label,
                        self.videos_label, self.runs_label):
                lab.setText("—")
            self.runs_label.setText(f"Could not read the file: {d['error']}")
            self.ok_button.setEnabled(False)
            self.output_button.setEnabled(False)
            self.add_button.setVisible(False)
            self.videos_info.setText("—")
            return
        self.ok_button.setEnabled(True)
        self.output_button.setEnabled(True)
        self.data_label.setText(str(d["data"]) + ("" if d["data_exists"] else "   (created when the first video is done)"))
        self.figures_label.setText(str(d["figures"]) if d["figures"] else "none (save_figures = false)")
        self.source_label.setText(f"Chosen in the interface: {d['override']} (not the folders written in the .toml)"
                                  if d["override"] is not None else "The folders written in the configuration file")
        self.reset_action.setEnabled(d["override"] is not None)
        self.done_label.setText(f"{d['n_done']} of {d['n_runs']} runs already have results there"
                                + (" — processing them again replaces them" if d["n_done"] else ""))
        self.videos_label.setText(d["videos"])
        self.runs_label.setText(f"{d['n_runs']} runs, {d['n_found']} videos found · depth {d['depth']:g} mm")
        self._show_videos(d["codes"], d["found"], d["done"])

    def _show_videos(self, codes: list[str], found=None, done=()):
        listed = set(codes)
        found = set(codes if found is None else found)
        self.queued = [c for c in (self.requested or self.folder_codes) if c in listed and c in found]
        self.redo = [c for c in self.queued if c in set(done)]
        if self.requested:
            inside = [c for c in self.requested if c in listed]
            self.missing = [c for c in self.requested if c not in listed]
            lines = [self._queue_text()] if self.queued else []
            if self.missing:
                lines.append(f"Not in this configuration: {', '.join(self.missing)} — no time window yet, so "
                             f"{'it' if len(self.missing) == 1 else 'they'} cannot be processed until added.")
            self.videos_info.setText("\n".join(lines))
            self.add_button.setText(f"Add {', '.join(self.missing[:4])}{'…' if len(self.missing) > 4 else ''} "
                                    "to this configuration…")
            self.add_button.setVisible(bool(self.missing))
            self.add_button.setObjectName("primary" if self.missing else "")
            self.ok_button.setText("Open in Processing" if not self.missing else "Open in Processing without "
                                   + ("it" if len(self.missing) == 1 else "them"))
            self.ok_button.setVisible(bool(inside))
            self.ok_button.setDefault(not self.missing)
            self.add_button.setDefault(bool(self.missing))
        else:
            self.missing = [c for c in self.folder_codes if c not in listed]
            n_in = sum(1 for c in self.folder_codes if c in listed)
            txt = f"{len(self.folder_codes)} videos in the folder, {n_in} in this configuration."
            if self.queued:
                txt += "\n" + self._queue_text()
            if self.missing:
                txt += (f"\nNot in it: {', '.join(self.missing)} — no time window, so they are not in the queue "
                        "(add them to process them).")
            self.videos_info.setText(txt)
            self.add_button.setText("Add them to this configuration…")
            self.add_button.setVisible(bool(self.missing))
            self.add_button.setObjectName("")
            self.ok_button.setText("Open in Processing")
            self.ok_button.setVisible(True)
            self.ok_button.setDefault(True)
        if self.decays:
            self.videos_info.setText(self.videos_info.text() + f"\nFree-decay {'video' if len(self.decays) == 1 else 'videos'} "
                                     f"{', '.join(self.decays)}: not in this queue — processed on the Damping page.")
        self.add_button.style().unpolish(self.add_button)
        self.add_button.style().polish(self.add_button)

    def _queue_text(self) -> str:
        """'Ticked in the queue: 18 videos (0900, 0905, …) — 12 already have results: …'."""
        q, r = self.queued, self.redo
        txt = f"Ticked in the queue: {len(q)} video{'s' if len(q) != 1 else ''} ({_codes(q)})"
        if r and len(r) == len(q) and len(q) > 1:
            txt += f" — all {len(q)} already have results there: processing them again replaces them"
        elif r:
            txt += (f" — {len(r)} already ha{'ve' if len(r) != 1 else 's'} results there ({_codes(r)}): processing "
                    f"{'them' if len(r) != 1 else 'it'} again replaces them")
        else:
            txt += " — none has results there yet"
        return txt

    def _add(self):
        if self.selected() is not None and self.missing:
            self.action = "add"
            self.accept()

    def _choose_output(self):
        c = self.selected()
        if c is None:
            return
        d = describe(c)
        start = d.get("override") or (Path(d["data"]).parent if d.get("data") else self.folder)
        p = QFileDialog.getExistingDirectory(self, "Folder for the results (data/ and figures/ are created inside)",
                                             str(start))
        if p:
            self._set_output(Path(p))

    def _set_output(self, folder: Path | None):
        c = self.selected()
        if c is None:
            return
        set_output_override(c, folder)
        self._show(self.list.currentRow())


def _codes(codes, n: int = 8) -> str:
    """'0900, 0905, 0910 … 1010' for long lists."""
    codes = list(codes)
    return ", ".join(codes) if len(codes) <= n else ", ".join(codes[:n - 2]) + " … " + codes[-1]


def _same(a: Path, b: Path) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return False
