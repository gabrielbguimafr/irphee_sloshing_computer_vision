"""Where the compiled manual (PDF) is, and how to open it at a section (no Qt).

The manual is written in LaTeX (``docs/manual/slosh_manual.tex``) and
compiled to ``slosh_manual.pdf`` next to it (``latexmk -pdf``). It is looked
for, in this order:

1. ``$SLOSH_MANUAL``: an explicit path to the PDF (e.g. a shared copy);
2. ``docs/manual/slosh_manual.pdf`` of the slosh folder, when the program runs
   from it (a clone or the unpacked zip);
3. ``slosh/docs/slosh_manual.pdf`` inside the installed package (copy the PDF
   to ``src/slosh/docs/`` before building a wheel; it is package data).

:func:`find_manual` returns the first that exists, or None (not compiled
yet); :func:`expected_locations` lists them for the message shown then.

Sections. The ``.tex`` loads hyperref with ``destlabel=true``, so every
``\\label{sec:…}`` is also a *named destination* of the PDF with the same
name. :data:`SECTIONS` maps each page of the interface to its label.
Opening a PDF at a named destination depends on the viewer:
:func:`viewer_command` builds the command for the default PDF viewer when
it is one that can (Edge / Chrome / Firefox and other browsers:
``file:///…pdf#nameddest=…``; Acrobat: ``/A nameddest=…``; SumatraPDF:
``-named-dest``; Evince / Atril / Xreader: ``--named-dest=``; Okular:
``file.pdf#dest``). For any other viewer it returns None and the PDF is
opened at its start (the interface then names the section to look for).
"""

from __future__ import annotations

from .i18n import N_

import os
import shutil
import subprocess
import sys
from pathlib import Path

from .paths import source_root

MANUAL_PDF = "slosh_manual.pdf"
ENV_MANUAL = "SLOSH_MANUAL"

# page of the interface -> (label of its section in slosh_manual.tex, title)
SECTIONS = {
    "home": ("sec:gui-home", N_("Home")),
    "configuration": ("sec:gui-config", N_("Configuration")),
    "calibration": ("sec:gui-calibration", N_("Calibration")),
    "processing": ("sec:gui-processing", N_("Processing")),
    "results": ("sec:gui-results", N_("Results")),
    "damping": ("sec:gui-damping", N_("Damping")),
    "duffing": ("sec:gui-duffing", N_("Duffing")),
    "library": ("sec:gui-library", N_("Configuration library")),
    "guide": ("sec:gui-guide", N_("Set-up guide")),
}

BROWSERS = {"msedge", "chrome", "chromium", "chromium-browser", "google-chrome", "google-chrome-stable",
            "brave", "brave-browser", "firefox", "vivaldi", "opera"}


# =========================================================================
# where
# =========================================================================
def expected_locations() -> list[Path]:
    """Every place the PDF is looked for, in order."""
    out: list[Path] = []
    env = os.environ.get(ENV_MANUAL, "").strip()
    if env:
        out.append(Path(env).expanduser())
    root = source_root()
    if root is not None:
        out.append(root / "docs" / "manual" / MANUAL_PDF)
    out.append(Path(__file__).resolve().parent / "docs" / MANUAL_PDF)
    return out


# the manual in the language of the interface, when it exists (pt_BR has none yet: English)
MANUAL_BY_LANGUAGE = {"fr": "slosh_manual_fr.pdf"}


def find_manual(language: str | None = None) -> Path | None:
    """The compiled manual — in ``language`` (default: that of the interface) when there is one,
    else the English one — or None when there is none yet."""
    from . import i18n
    lang = language or i18n.language()
    own = MANUAL_BY_LANGUAGE.get(lang)
    if own:
        for p in expected_locations():
            q = p.with_name(own) if p.name == MANUAL_PDF else None
            if q is not None and q.is_file():
                return q
    for p in expected_locations():
        if p.is_file():
            return p
    return None


def manual_source() -> Path | None:
    """The LaTeX source of the manual (only in the slosh folder)."""
    root = source_root()
    tex = root / "docs" / "manual" / "slosh_manual.tex" if root is not None else None
    return tex if tex is not None and tex.is_file() else None


# =========================================================================
# opening at a section
# =========================================================================
def command_for(viewer: str, pdf: Path, dest: str) -> list[str] | None:
    """The command that opens ``pdf`` at the named destination ``dest`` with
    the program ``viewer`` (path of its executable), or None when that viewer
    is not known to support it."""
    pdf = Path(pdf).resolve()
    name = Path(viewer).name.lower()
    for ext in (".exe", ".app"):
        name = name.removesuffix(ext)
    if name in BROWSERS:
        return [viewer, f"{pdf.as_uri()}#nameddest={dest}"]
    if name in ("acrobat", "acrord32", "acrord64"):
        return [viewer, "/A", f"nameddest={dest}", str(pdf)]
    if name == "sumatrapdf":
        return [viewer, "-named-dest", dest, str(pdf)]
    if name in ("evince", "atril", "xreader"):
        return [viewer, f"--named-dest={dest}", str(pdf)]
    if name == "okular":
        return [viewer, f"{pdf}#{dest}"]
    return None


def default_pdf_viewer() -> str | None:
    """Executable of the program this system opens PDF files with (None when
    it cannot be told: then the PDF is simply opened)."""
    try:
        if sys.platform == "win32":
            return _windows_viewer()
        if sys.platform.startswith("linux"):
            return _linux_viewer()
    except Exception:  # noqa: BLE001 — any failure: open the PDF the plain way
        return None
    return None              # macOS: Preview cannot jump to a named destination


def viewer_command(pdf: Path, dest: str) -> list[str] | None:
    """Command that opens ``pdf`` at ``dest`` with the default viewer, or None."""
    viewer = default_pdf_viewer()
    return command_for(viewer, pdf, dest) if viewer else None


def launch(cmd: list[str]) -> bool:
    """Starts the viewer without waiting for it. False when it cannot start."""
    try:
        kw = {"close_fds": True}
        if sys.platform == "win32":
            kw["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0)
        else:
            kw["start_new_session"] = True
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
        return True
    except OSError:
        return False


def _windows_viewer() -> str | None:
    import ctypes
    from ctypes import wintypes
    ASSOCSTR_EXECUTABLE = 2
    n = wintypes.DWORD(1024)
    buf = ctypes.create_unicode_buffer(1024)
    hr = ctypes.windll.shlwapi.AssocQueryStringW(0, ASSOCSTR_EXECUTABLE, ".pdf", "open", buf, ctypes.byref(n))
    exe = buf.value if hr == 0 else ""
    return exe if exe and Path(exe).is_file() else None


def _linux_viewer() -> str | None:
    """The Exec program of the .desktop file that xdg-mime gives for PDF."""
    if not shutil.which("xdg-mime"):
        return None
    desk = subprocess.run(["xdg-mime", "query", "default", "application/pdf"], capture_output=True,
                          text=True, timeout=5).stdout.strip()
    if not desk:
        return None
    dirs = [os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))]
    dirs += os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
    for d in dirs:
        f = Path(d) / "applications" / desk
        if f.is_file():
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("Exec="):
                    prog = line[5:].split()[0] if line[5:].split() else ""
                    return shutil.which(prog) or None
    return None
