"""Reading and classifying the content of an experiment folder (no Qt).

Recognises what the pipeline uses and produces:

- frequency videos ``<prefix>_<freq>.mp4`` (freq = Ω×1000, 4 digits);
- free-decay videos ``<prefix>_<freq>d.mp4``;
- calibration files (``calibracao_decaimento.mat``, ``offsets_paredes.mat``,
  names written by the MATLAB calibration);
- results (current slosh names and legacy MATLAB ``dados_*.dat``), figures
  and ``.toml`` configurations.
"""

from __future__ import annotations

from ..i18n import N_, tr

import re
from dataclasses import dataclass, field
from pathlib import Path

from ..filenames import classify_name

VIDEO_EXT = {".mp4", ".avi", ".mov", ".mkv", ".m4v", ".mpg", ".mpeg", ".wmv"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif"}
TEXT_EXT = {".txt", ".md", ".log", ".json", ".m", ".py"}
SHEET_EXT = {".csv": tr("Table (.csv)"), ".xlsx": tr("Spreadsheet (.xlsx)"), ".xlsm": tr("Spreadsheet (.xlsm)"),
             ".xls": tr("Spreadsheet (.xls, old format)")}   # data from elsewhere: plotted on Results
CALIBRATION_FILES = ("calibracao_decaimento.mat", "offsets_paredes.mat")

# Categories used by the type filter of the interface (in display order)
CATEGORIES = [N_("Folders"), N_("Videos"), N_("Calibration"), N_("Results"), N_("Figures"), N_("Configs"), N_("Other")]

_RE_FREQ = re.compile(r"_(\d{4})(d?)$")          # ..._0960  |  ..._1000d


@dataclass
class Entry:
    """One classified item of a folder."""

    path: Path
    kind: str            # internal key (e.g. 'video_freq', 'calibration', 'dat_response')
    label: str           # text shown in the "Type" column
    category: str        # one of CATEGORIES
    size: int | None     # bytes (None for folders)
    modified: float      # timestamp
    freq: str | None = None     # '0960', '1000d'
    omega: float | None = None  # 0.960 (None for free decay)

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def is_folder(self) -> bool:
        return self.kind == "folder"


def freq_from_name(stem: str) -> tuple[str | None, float | None, bool]:
    """'064_4000_0960' -> ('0960', 0.96, False);  '064_4000_1000d' -> ('1000d', None, True)."""
    m = _RE_FREQ.search(stem)
    if not m:
        return None, None, False
    decay = m.group(2) == "d"
    return m.group(1) + m.group(2), (None if decay else int(m.group(1)) / 1000), decay


def _omega(freq: str | None) -> float | None:
    return int(freq) / 1000 if freq and not freq.endswith("d") else None


def classify(path: Path) -> Entry:
    path = Path(path)
    try:
        st = path.stat()
        size, modified = st.st_size, st.st_mtime
    except OSError:
        size, modified = None, 0.0

    name, ext, stem = path.name.lower(), path.suffix.lower(), path.stem

    def e(kind, label, cat, freq=None, omega=None):
        return Entry(path, kind, label, cat, None if kind == "folder" else size, modified, freq, omega)

    if path.is_dir():
        return e("folder", tr("Folder"), "Folders")

    if ext in VIDEO_EXT:
        freq, omega, decay = freq_from_name(stem)
        if decay:
            return e("video_decay", tr("Free-decay video"), "Videos", freq)
        if freq:
            return e("video_freq", tr("Frequency video"), "Videos", freq, omega)
        return e("video", tr("Video"), "Videos")

    if ext == ".mat":
        if name == "calibracao_decaimento.mat":
            return e("calibration", tr("Calibration — rest / free decay"), "Calibration")
        if name == "offsets_paredes.mat":
            return e("calibration", tr("Calibration — walls"), "Calibration")
        return e("mat", tr("MATLAB file (.mat)"), "Other")

    known = classify_name(path.name)
    if known is not None:
        role, _kind, freq = known
        if ext == ".npz":
            return e("npz", tr("Full result (.npz)"), "Results", freq, _omega(freq))
        if role == "series":
            return e("dat_series", tr("Result — time series"), "Results", freq, _omega(freq))
        return e("dat_response", tr("Result — response curve"), "Results")
    if ext == ".dat":
        return e("dat", tr("Data (.dat)"), "Results")
    if ext == ".npz":
        return e("npz", tr("NumPy archive (.npz)"), "Results")

    if ext == ".toml":
        return e("config", tr("Experiment config"), "Configs")
    if ext in SHEET_EXT:
        return e("table", SHEET_EXT[ext], "Results")
    if ext in IMAGE_EXT:
        return e("image", tr("Figure / image"), "Figures")
    if ext in TEXT_EXT:
        return e("text", tr("Text"), "Other")
    return e("other", tr("{upper} file").format(upper=ext[1:].upper()) if ext else tr("File"), "Other")


def list_folder(folder: Path, show_hidden: bool = False) -> list[Entry]:
    """Direct content of the folder: sub-folders first, then files, by name."""
    folder = Path(folder)
    items = []
    for p in folder.iterdir():
        if not show_hidden and (p.name.startswith(".") or p.name == "__pycache__"):
            continue
        items.append(classify(p))
    items.sort(key=lambda x: (not x.is_folder, x.name.lower()))
    return items


# =========================================================================
# Folder summary (what can be done with it)
# =========================================================================
@dataclass
class FolderSummary:
    folder: Path
    videos_freq: list[Entry] = field(default_factory=list)
    videos_decay: list[Entry] = field(default_factory=list)
    calibration: dict[str, Path] = field(default_factory=dict)   # file name -> path found
    configs: list[Path] = field(default_factory=list)
    result_folders: list[Path] = field(default_factory=list)     # folders with result files
    n_figures: int = 0

    @property
    def omegas(self) -> list[float]:
        return sorted(v.omega for v in self.videos_freq if v.omega is not None)

    @property
    def calibration_complete(self) -> bool:
        return all(n in self.calibration for n in CALIBRATION_FILES)


def _has_results(p: Path) -> bool:
    try:
        return any(q.suffix.lower() == ".dat" and classify_name(q.name) is not None for q in p.iterdir())
    except OSError:
        return False


def summarize(folder: Path, items: list[Entry] | None = None) -> FolderSummary:
    """Summary of the folder and of its direct sub-folders (e.g. dados_brutos/, images/)."""
    folder = Path(folder)
    items = list_folder(folder) if items is None else items
    s = FolderSummary(folder)
    for it in items:
        if it.kind == "video_freq":
            s.videos_freq.append(it)
        elif it.kind == "video_decay":
            s.videos_decay.append(it)
        elif it.kind == "config":
            s.configs.append(it.path)
        elif it.kind == "image":
            s.n_figures += 1
    s.videos_freq.sort(key=lambda v: v.omega or 0)

    # calibration and results: in the folder itself and in its direct sub-folders
    candidates = [folder] + [it.path for it in items if it.is_folder]
    for p in candidates:
        for name in CALIBRATION_FILES:
            if name not in s.calibration and (p / name).is_file():
                s.calibration[name] = p / name
        if _has_results(p):
            s.result_folders.append(p)
    return s


def video_pattern(videos: list[Entry]) -> Path | None:
    """``<folder>/<prefix>_{freq}<ext>`` shared by most frequency videos (None if none).

    '064_4000_0960.mp4', '064_4000_0965.mp4' -> '…/064_4000_{freq}.mp4'.
    """
    from collections import Counter
    pats = Counter()
    for v in videos:
        m = _RE_FREQ.search(v.path.stem)
        if m and not m.group(2):
            pats[v.path.parent / (v.path.stem[:m.start(1)] + "{freq}" + v.path.suffix)] += 1
    return pats.most_common(1)[0][0] if pats else None


def drop_target(paths) -> tuple[Path, str | None] | None:
    """Folder to open for paths dropped on the window, and the name to select in it.

    A folder is opened as it is (the first one, if several are dropped); a file
    (e.g. a video) opens the folder that contains it, with the file selected.
    None when nothing dropped exists on disk."""
    existing = [Path(p) for p in paths if p and Path(p).exists()]
    folder = next((p for p in existing if p.is_dir()), None)
    if folder is not None:
        return folder, None
    f = next(iter(existing), None)
    return (f.parent, f.name) if f is not None else None


def human_size(n: int | None) -> str:
    if n is None:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return ""
