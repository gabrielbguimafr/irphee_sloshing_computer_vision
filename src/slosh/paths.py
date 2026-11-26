"""Where slosh keeps its files, on Windows, macOS and Linux (no Qt).

The *workspace* is the folder with the user's files:

    <workspace>/
      configs/     configuration library (.toml)
      results/     default place of the results (one folder per test series)

It is, in this order:

1. ``$SLOSH_HOME`` when set (e.g. a shared drive, or a test);
2. the slosh folder itself when the program runs from it (a clone or the
   unpacked zip started with START_GUI.bat / start_gui.sh) and it can be
   written — the configs/ and results/ next to the code, as always;
3. otherwise (installed with pip, read-only folder such as Program Files or
   /opt) a ``slosh`` folder in the user's documents:

   =========  =====================================================
   Windows    the Documents known folder (follows a OneDrive move),
              e.g. ``C:\\Users\\<you>\\Documents\\slosh``
   macOS      ``~/Documents/slosh``
   Linux      ``$XDG_DOCUMENTS_DIR/slosh`` (``~/.config/user-dirs.dirs``),
              else ``~/Documents/slosh``, else ``~/slosh``
   =========  =====================================================

:func:`ensure_workspace` creates the folders on the first run (and again if
they were deleted); it never overwrites anything. Settings of the interface
(QSettings) and the replay cache (system temporary folder) are kept where
each system expects them and are not part of the workspace.

:func:`prepare_output` creates the result folders of a configuration and
checks that they can be written BEFORE a video is processed, so a wrong path
fails at once instead of after minutes of processing.
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

APP = "slosh"
ENV_HOME = "SLOSH_HOME"

RESULTS_README = """# results

Default place for what slosh writes, one folder per test series (the `name`
of its configuration):

    results/<name>/data/      time series and response curves (.dat), result_<f>.npz,
                              calibration.json (+ calibration_check.png)
    results/<name>/figures/   .png figures

The configuration files point here ([paths] output_data and output_figures).
Another folder can be chosen without editing them: *Results folder…* next to *Results*
on the Processing page, or `slosh run <config> --output <folder>`.
"""

CONFIGS_README = """# configs

Configuration library of slosh: one .toml file per test series (videos, tank,
ROIs, detection, runs). Create them on the Configuration page (*New*), import
MATLAB parameters (`slosh import-matlab`), or copy one and edit it.
Relative paths inside a .toml are relative to the .toml itself.
"""


# =========================================================================
# where
# =========================================================================
def source_root() -> Path | None:
    """The slosh folder (README, configs/, results/, src/) when the program
    runs from it; None when it is installed as a package."""
    root = Path(__file__).resolve().parents[2]
    if (root / "pyproject.toml").is_file() and (root / "src" / APP).is_dir():
        return root
    return None


def _windows_documents() -> Path | None:
    """Documents known folder of Windows (it may have been moved, e.g. to OneDrive)."""
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                        ("Data4", wintypes.BYTE * 8)]

        # FOLDERID_Documents {FDD39AD0-238F-46AF-ADB4-6C85480369C7}
        fid = GUID(0xFDD39AD0, 0x238F, 0x46AF, (wintypes.BYTE * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7))
        out = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(fid), 0, None, ctypes.byref(out)) != 0:
            return None
        try:
            return Path(out.value) if out.value else None
        finally:
            ctypes.windll.ole32.CoTaskMemFree(out)
    except Exception:  # noqa: BLE001 — any failure: the fallback below
        return None


def _xdg_documents(home: Path) -> Path | None:
    """``XDG_DOCUMENTS_DIR`` of Linux desktops (environment or ~/.config/user-dirs.dirs)."""
    v = os.environ.get("XDG_DOCUMENTS_DIR")
    if not v:
        cfg = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "user-dirs.dirs"
        try:
            m = re.search(r'^XDG_DOCUMENTS_DIR="?([^"\n]+)"?', cfg.read_text(encoding="utf-8"), re.MULTILINE)
            v = m.group(1) if m else None
        except OSError:
            v = None
    if not v:
        return None
    p = Path(v.replace("$HOME", str(home)).replace("${HOME}", str(home))).expanduser()
    return p if p.is_absolute() and p != home else None


def documents_dir(platform: str | None = None) -> Path:
    """The user's documents folder on this system."""
    platform = platform or sys.platform
    home = Path.home()
    if platform == "win32":
        p = _windows_documents()
        return p if p is not None else home / "Documents"
    if platform == "darwin":
        return home / "Documents"
    p = _xdg_documents(home)
    if p is not None:
        return p
    return home / "Documents" if (home / "Documents").is_dir() else home


def is_writable(folder: Path) -> bool:
    """True when files can be created in ``folder`` (created if missing)."""
    try:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".slosh-write-test-", delete=True):
            pass
        return True
    except OSError:
        return False


def workspace() -> Path:
    """Folder of the user's configs/ and results/ (see the module docstring)."""
    env = os.environ.get(ENV_HOME, "").strip()
    if env:
        return Path(env).expanduser().resolve()
    root = source_root()
    if root is not None and _root_writable(root):
        return root
    return documents_dir() / APP


def _root_writable(root: Path) -> bool:
    for sub in ("configs", "results"):
        d = root / sub
        if d.is_dir() and not os.access(d, os.W_OK):
            return False
    return os.access(root, os.W_OK)


def configs_dir() -> Path:
    return workspace() / "configs"


def results_dir() -> Path:
    return workspace() / "results"


def example_configs_dir() -> Path | None:
    """The configs shipped with slosh (its own folder when it runs from one)."""
    root = source_root()
    return root / "configs" if root is not None and (root / "configs").is_dir() else None


# =========================================================================
# first run
# =========================================================================
@dataclass
class Workspace:
    root: Path
    configs: Path
    results: Path
    created: list[Path] = field(default_factory=list)   # folders / files made now (first run)
    problems: list[str] = field(default_factory=list)

    def describe(self) -> str:
        what = "created" if self.created else "found"
        return f"Workspace {what}: {self.root} (configs/, results/)"


def ensure_workspace(log=None) -> Workspace:
    """Creates configs/ and results/ of the workspace when they are missing,
    each with a short README. Never overwrites a file. When the workspace
    cannot be written, the problem is returned (and logged), not raised: the
    program still starts and the user can choose other folders."""
    root = workspace()
    ws = Workspace(root, root / "configs", root / "results")
    for folder, readme, text in ((ws.configs, "README.md", CONFIGS_README), (ws.results, "README.md", RESULTS_README)):
        try:
            if not folder.is_dir():
                folder.mkdir(parents=True, exist_ok=True)
                ws.created.append(folder)
            f = folder / readme
            if not f.exists() and not any(folder.iterdir()):        # an empty, new folder: say what it is for
                f.write_text(text, encoding="utf-8")
                ws.created.append(f)
        except OSError as e:
            ws.problems.append(f"{folder}: {e.strerror or e}")
    if log is not None:
        if ws.created:
            log(f"First run: created {', '.join(str(p) for p in ws.created if p.suffix != '.md')}")
        for p in ws.problems:
            log(f"WARNING: cannot create the slosh folder {p} — set {ENV_HOME} or choose another folder")
    return ws


# =========================================================================
# result folders of a configuration
# =========================================================================
def prepare_output(*folders: Path) -> list[Path]:
    """Creates the result folders and checks they can be written. Raises
    OSError with a readable message (which folder, why) otherwise. Returns
    the folders created now."""
    made = []
    for folder in folders:
        if folder is None:
            continue
        folder = Path(folder)
        existed = folder.is_dir()
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise OSError(f"cannot create the result folder {folder}: {e.strerror or e}") from e
        if not is_writable(folder):
            raise OSError(f"the result folder {folder} cannot be written (permissions, read-only drive?)")
        if not existed:
            made.append(folder)
    return made


# =========================================================================
# paths written in configuration files
# =========================================================================
_WIN_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")


def portable_path(text: str, platform: str | None = None) -> str:
    """A path of a configuration file, as this system understands it.

    ``~`` is the home folder on every system. On macOS / Linux, ``\\`` of a
    relative path written on Windows becomes ``/`` (``..\\videos\\a.mp4``),
    and an absolute Windows path (``D:\\videos``) is refused with a clear
    message instead of becoming a strange folder named ``D:``.
    """
    platform = platform or sys.platform
    s = str(text).strip()
    if platform != "win32":
        if _WIN_DRIVE.match(s):
            raise ValueError(f"{s!r} is a Windows path; on this computer use a path of this system "
                             "(or a path relative to the .toml file)")
        s = s.replace("\\", "/")
    if s.startswith("~"):
        s = str(Path(s).expanduser())
    return s
