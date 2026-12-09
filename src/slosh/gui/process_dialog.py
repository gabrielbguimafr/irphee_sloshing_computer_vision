"""Home → *Process these videos*: choose the configuration, and see where its results go.

For each configuration whose videos are in the folder: the file, the videos,
the depth, the number of runs and, above all, **where the results go** (the
data folder and the figures folder, and whether they come from the file or
were chosen in the interface) with how many runs already have results there.
*Results folder…* changes it (the same per-configuration choice as on the
Processing page); *Open in Processing* uses the selected configuration.
"""

from __future__ import annotations

from ..i18n import tr, trn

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
from ..filenames import processed_freqs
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
        done = set(processed_freqs(cfg.output_data)) if cfg.output_data.is_dir() else set()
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
        self.setWindowTitle(tr("Process these videos"))
        self.setMinimumWidth(720)
        self.folder = Path(folder)
        self.configs = [Path(c) for c in configs]

        top = QLabel((tr('Configurations using the videos of {name}:') if len(configs) > 1 else tr('Configuration using the videos of {name}:')).format(name=self.folder.name)
                     if len(configs) > 1 else tr("Configuration of the videos of {name}:").format(name=self.folder.name))
        self.list = QListWidget()
        self.list.setMaximumHeight(max(60, min(160, 28 * len(configs) + 8)))
        for c in self.configs:
            it = QListWidgetItem(f"{c.name}    —    {c.parent}")
            it.setToolTip(str(c))
            self.list.addItem(it)
        self.list.currentRowChanged.connect(self._show)

        box = QGroupBox(tr("Where the results go"))
        f = QFormLayout(box)
        self.data_label, self.figures_label, self.source_label, self.done_label = (_path_label() for _ in range(4))
        f.addRow(tr("Data (.dat)"), self.data_label)
        f.addRow(tr("Figures"), self.figures_label)
        f.addRow("", self.source_label)
        f.addRow(tr("Already there"), self.done_label)
        self.output_button = QToolButton()
        self.output_button.setText(tr("Results folder…"))
        self.output_button.setToolTip(tr("Save the results of this configuration in another folder (data/ and figures/ "
                                      "are created inside); the videos and the .toml are not changed"))
        self.output_button.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self.output_button)
        menu.addAction(tr("Save the results in another folder…"), self._choose_output)
        self.reset_action = menu.addAction(tr("Save the results in the folders of the configuration file"),
                                           lambda: self._set_output(None))
        self.output_button.setMenu(menu)
        f.addRow("", self.output_button)

        info = QGroupBox(tr("Configuration"))
        g = QFormLayout(info)
        self.file_label, self.videos_label, self.runs_label = (_path_label() for _ in range(3))
        g.addRow(tr("File"), self.file_label)
        g.addRow(tr("Videos"), self.videos_label)
        g.addRow(tr("Runs"), self.runs_label)

        vbox = QGroupBox(tr("Videos"))
        vl = QVBoxLayout(vbox)
        self.videos_info = _path_label()
        vl.addWidget(self.videos_info)
        self.add_button = QPushButton(tr("Add to this configuration…"))
        self.add_button.setToolTip(tr("Opens the configuration with a row for each of these videos and the set-up "
                                   "guide at their time windows; then Processing"))
        self.add_button.clicked.connect(self._add)
        vl.addWidget(self.add_button, 0, Qt.AlignLeft)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.ok_button = QPushButton(tr("Open in Processing"))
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
            self.runs_label.setText(tr("Could not read the file: {d}").format(d=d['error']))
            self.ok_button.setEnabled(False)
            self.output_button.setEnabled(False)
            self.add_button.setVisible(False)
            self.videos_info.setText("—")
            return
        self.ok_button.setEnabled(True)
        self.output_button.setEnabled(True)
        self.data_label.setText(str(d["data"]) + ("" if d["data_exists"] else tr("   (created when the first video is done)")))
        self.figures_label.setText(str(d["figures"]) if d["figures"] else tr("none (save_figures = false)"))
        self.source_label.setText(tr("Chosen in the interface: {d} (not the folders written in the .toml)").format(d=d['override'])
                                  if d["override"] is not None else tr("The folders written in the configuration file"))
        self.reset_action.setEnabled(d["override"] is not None)
        self.done_label.setText(tr("{d} of {d2} runs already have results there").format(d=d['n_done'], d2=d['n_runs'])
                                + (tr(" — processing them again replaces them") if d["n_done"] else ""))
        self.videos_label.setText(d["videos"])
        self.runs_label.setText(tr("{d} runs, {d2} videos found · depth {d3:g} mm").format(d=d['n_runs'], d2=d['n_found'], d3=d['depth']))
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
                lines.append((tr("Not in this configuration: {codes} — no time window yet, so it cannot be processed "
                                 "until added.") if len(self.missing) == 1 else
                              tr("Not in this configuration: {codes} — no time window yet, so they cannot be processed "
                                 "until added.")).format(codes=", ".join(self.missing)))
            self.videos_info.setText("\n".join(lines))
            self.add_button.setText(tr("Add {join}{v} to this configuration…").format(join=', '.join(self.missing[:4]), v='…' if len(self.missing) > 4 else ''))
            self.add_button.setVisible(bool(self.missing))
            self.add_button.setObjectName("primary" if self.missing else "")
            self.ok_button.setText(tr("Open in Processing") if not self.missing else
                                   tr("Open in Processing without it") if len(self.missing) == 1 else
                                   tr("Open in Processing without them"))
            self.ok_button.setVisible(bool(inside))
            self.ok_button.setDefault(not self.missing)
            self.add_button.setDefault(bool(self.missing))
        else:
            self.missing = [c for c in self.folder_codes if c not in listed]
            n_in = sum(1 for c in self.folder_codes if c in listed)
            txt = tr("{len} videos in the folder, {n_in} in this configuration.").format(len=len(self.folder_codes), n_in=n_in)
            if self.queued:
                txt += "\n" + self._queue_text()
            if self.missing:
                txt += (tr("\nNot in it: {join} — no time window, so they are not in the queue (add them to process them).").format(join=', '.join(self.missing)))
            self.videos_info.setText(txt)
            self.add_button.setText(tr("Add them to this configuration…"))
            self.add_button.setVisible(bool(self.missing))
            self.add_button.setObjectName("")
            self.ok_button.setText(tr("Open in Processing"))
            self.ok_button.setVisible(True)
            self.ok_button.setDefault(True)
        if self.decays:
            self.videos_info.setText(self.videos_info.text() + (tr('\nFree-decay video {join}: not in this queue — processed on the Damping page.') if len(self.decays) == 1 else tr('\nFree-decay videos {join}: not in this queue — processed on the Damping page.')).format(join=', '.join(self.decays)))
        self.add_button.style().unpolish(self.add_button)
        self.add_button.style().polish(self.add_button)

    def _queue_text(self) -> str:
        """'Ticked in the queue: 18 videos (0900, 0905, …) — 12 already have results: …'."""
        q, r = self.queued, self.redo
        txt = tr("Ticked in the queue: {videos} ({codes})").format(videos=trn(len(q), "1 video", "{n} videos"),
                                                                  codes=_codes(q))
        if r and len(r) == len(q) and len(q) > 1:
            txt += tr(" — all {n} already have results there: processing them again replaces them").format(n=len(q))
        elif r and len(r) == 1:
            txt += tr(" — 1 already has results there ({codes}): processing it again replaces them").format(
                codes=_codes(r))
        elif r:
            txt += tr(" — {n} already have results there ({codes}): processing them again replaces them").format(
                n=len(r), codes=_codes(r))
        else:
            txt += tr(" — none has results there yet")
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
        p = QFileDialog.getExistingDirectory(self, tr("Folder for the results (data/ and figures/ are created inside)"),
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
