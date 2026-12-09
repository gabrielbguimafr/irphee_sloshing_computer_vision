"""Videos whose names do not follow ``<prefix>_<freq>.mp4`` (no Qt).

Such a video enters no configuration: the runs are found by replacing
``{freq}`` in the video pattern of the configuration. Home warns about them
and offers to rename them; the renaming itself only happens after the user
confirms it (it changes the files of the experiment).

Checked:

- a video without a frequency code (``exp_960.mp4``, ``exp-0960.mp4``,
  ``exp_0.96.mp4``, ``exp_1000D.mp4``, ``exp_0960_2.mp4``, ``setup.mov``…);
- a video with a code but another prefix or format than the series
  (``old_0960.mp4`` next to ``exp_0900.mp4`` … ``exp_1000.mp4``).

A new name is suggested only when it is unambiguous and free; the user can
always type another one.
"""

from __future__ import annotations

from ..i18n import tr

import os
import re
from dataclasses import dataclass
from pathlib import Path

from .scan import Entry, video_pattern

VIDEO_KINDS = ("video", "video_freq", "video_decay")
NAME_RE = re.compile(r"^(?P<prefix>.*_)(?P<code>\d{4}d?)(?P<ext>\.[^.]+)$")   # exp_0960.mp4, exp_1000d.mp4
_FORBIDDEN = set('<>:"/\\|?*')


@dataclass(frozen=True)
class Pattern:
    """``<prefix>{freq}<ext>``: the names of the series (e.g. ``exp_`` and ``.mp4``)."""

    prefix: str
    ext: str
    source: str            # where it comes from (shown in the warning)

    def name(self, code: str) -> str:
        return f"{self.prefix}{code}{self.ext}"

    @property
    def text(self) -> str:
        return self.name("{freq}")


@dataclass
class Misnamed:
    """A video outside the pattern: why, and the name proposed (None: none is safe)."""

    path: Path
    reason: str
    suggestion: str | None = None
    note: str = ""         # why there is no suggestion, or what the suggestion assumes
    sure: bool = True      # False: the suggestion is a guess (ticked only by the user)

    @property
    def name(self) -> str:
        return self.path.name


def series_pattern(videos: list[Entry], cfg_pattern: str | None = None, cfg_name: str = "") -> Pattern | None:
    """The pattern of the folder: the video pattern of its configuration if there
    is one, else the one most frequency videos share (None: no series yet)."""
    if cfg_pattern:
        name = Path(cfg_pattern).name
        if name.count("{freq}") == 1:
            pre, post = name.split("{freq}")
            if "." in post and not post.startswith("d"):
                return Pattern(pre, post, tr("the video pattern of {v}").format(v=cfg_name or 'the configuration'))
    pat = video_pattern([e for e in videos if e.kind == "video_freq"])
    if pat is None:
        return None
    pre, post = pat.name.split("{freq}")
    return Pattern(pre, post, tr("the names of the other videos"))


# a frequency at the end of the name, written in another way
_DECIMAL = re.compile(r"(?P<head>.*?)[ _\-.]?(?P<int>[0-9])[.,_](?P<frac>[0-9]{2,3})(?P<d>[dD]?)$")   # 0.96, 1,050
_DIGITS = re.compile(r"(?P<head>.*?)(?P<sep>[ _\-.]?)(?P<code>[0-9]{3,4})(?P<d>[dD]?)$")         # 960, -0960
_EXTRA = re.compile(r"(?P<head>.*_)(?P<code>[0-9]{4})(?P<d>d?)(?P<extra>[ _\-(].*)$")           # _0960_2, _0960 (1)


def _guess_code(stem: str) -> tuple[str, str, str] | None:
    """(head, code, note) for a name without a proper code, or None."""
    m = _DECIMAL.fullmatch(stem)
    if m and m.group("head") and not m.group("head")[-1].isdigit():   # exp_10_50: not a decimal Ω
        code = f"{int(m.group('int')) * 1000 + int(m.group('frac').ljust(3, '0')):04d}"
        if code != "0000":
            return m.group("head"), code + m.group("d").lower(), f"Ω = {m.group('int')}.{m.group('frac')}"
    m = _DIGITS.fullmatch(stem)
    if m and m.group("head") and not m.group("head")[-1].isdigit():
        code = m.group("code").rjust(4, "0")
        note = tr("{group} read as {code} (Ω = {v:.3f})").format(group=m.group('code'), code=code, v=int(code) / 1000) if len(m.group("code")) == 3 else ""
        return m.group("head"), code + m.group("d").lower(), note
    return None


def _prefix(head: str) -> str:
    """Own prefix of a name, ending with one '_' (``exp-`` → ``exp_``)."""
    return head.rstrip(" _-.") + "_"


def check_video(entry: Entry, pattern: Pattern | None) -> Misnamed | None:
    """None when the name of the video follows the pattern of the series."""
    if entry.kind not in VIDEO_KINDS:
        return None
    path, stem, ext = entry.path, entry.path.stem, entry.path.suffix
    if entry.kind == "video":
        m = _EXTRA.fullmatch(stem)
        if m:
            code = m.group("code") + m.group("d")
            prefix = pattern.prefix if pattern else m.group("head")
            target = prefix + code + (pattern.ext if pattern and pattern.ext.lower() == ext.lower() else ext)
            return Misnamed(path, tr("something after the frequency code: “{group}”").format(group=m.group('extra')), target,
                            tr("a retake or a copy? Check before renaming"), sure=False)
        g = _guess_code(stem)
        if g is None:
            return Misnamed(path, tr("no frequency code at the end of the name (<prefix>_<freq>, freq = Ω×1000 "
                                  "in 4 digits)"), None, tr("type the name: only you know its frequency"))
        head, code, note = g
        prefix = pattern.prefix if pattern else _prefix(head)
        return Misnamed(path, tr("the frequency code is not written as _<4 digits>"), prefix + code + ext, note,
                        sure="read as" not in note)
    if pattern is None:
        return None
    m = NAME_RE.fullmatch(path.name)
    code = m.group("code") if m else entry.freq
    if m and m.group("prefix") == pattern.prefix and m.group("ext").lower() == pattern.ext.lower():
        return None
    if ext.lower() != pattern.ext.lower():
        return Misnamed(path, tr("format {ext} — the series is read as {text} ({source})").format(ext=ext, text=pattern.text, source=pattern.source), None,
                        tr("renaming does not convert a video: convert it, or change the pattern of the configuration"))
    return Misnamed(path, tr("prefix “{v}” — the series is {text} ({source})").format(v=m.group('prefix') if m else stem, text=pattern.text, source=pattern.source), pattern.name(code), "")


def misnamed_videos(items: list[Entry], pattern: Pattern | None) -> list[Misnamed]:
    """Videos of the folder outside the pattern. A suggestion that is already the
    name of a file, or that two videos would share, is withdrawn."""
    out = [m for m in (check_video(e, pattern) for e in items) if m is not None]
    taken = {e.name.lower() for e in items}
    wanted: dict[str, int] = {}
    for m in out:
        if m.suggestion:
            wanted[m.suggestion.lower()] = wanted.get(m.suggestion.lower(), 0) + 1
    for m in out:
        s = m.suggestion
        if not s or s.lower() == m.name.lower() and s != m.name:     # a change of case only: fine
            continue
        if s.lower() in taken:
            m.suggestion, m.note = None, tr("{s} already exists: keep one of the two (a retake?)").format(s=s)
        elif wanted[s.lower()] > 1:
            m.suggestion, m.note = None, tr("{s} would be the name of several videos").format(s=s)
    return out


def check_new_name(old: Path, new: str, others: set[str], pattern: Pattern | None) -> str:
    """Why ``new`` cannot be the name of ``old`` ("" if it can). ``others``: the
    other names (lower case) of the folder after the renaming."""
    new = new.strip()
    if not new:
        return tr("empty name")
    if any(c in _FORBIDDEN for c in new) or new.endswith((" ", ".")):
        return tr("a file name cannot contain < > : \" / \\ | ? * nor end with a space or a point")
    if Path(new).suffix.lower() != old.suffix.lower():
        return tr("keep the extension {suffix}: renaming does not convert the video").format(suffix=old.suffix)
    if new.lower() in others:
        return tr("{new} already exists").format(new=new)
    m = NAME_RE.fullmatch(new)
    if m is None:
        return tr("still outside <prefix>_<freq>.mp4 (freq: 4 digits, d at the end for the free decay)")
    if pattern is not None and m.group("prefix") != pattern.prefix:
        return tr("the prefix is not that of the series ({text})").format(text=pattern.text)
    if pattern is not None and m.group("ext").lower() != pattern.ext.lower():
        return tr("the series is {text}: a {group} video stays outside it (convert it)").format(text=pattern.text, group=m.group('ext'))
    return ""


def rename_videos(folder: Path, pairs: list[tuple[str, str]]) -> tuple[list[tuple[str, str]], list[str]]:
    """Renames ``old → new`` in ``folder``; never replaces a file. (done, errors)."""
    folder = Path(folder)
    done, errors = [], []
    pending = []
    for old, new in pairs:
        if Path(new).name != new or new in ("", ".", ".."):
            errors.append(tr("{old}: {new} is not a name").format(old=old, new=new))
        else:
            pending.append((old, new))
    # a → b while b → c: b first. What still waits on a taken name at the end is an error.
    while pending:
        later, moved = [], False
        olds = {o.lower() for o, _n in pending}
        for old, new in pending:
            dst = folder / new
            if dst.exists() and old.lower() != new.lower():
                if new.lower() in olds:
                    later.append((old, new))
                else:
                    errors.append(tr("{old}: {new} already exists").format(old=old, new=new))
                continue
            try:
                os.rename(folder / old, dst)
            except OSError as e:
                errors.append(f"{old}: {e.strerror or e}")     # e.g. the video is open in another program
                continue
            done.append((old, new))
            moved = True
        if not moved:
            errors += [tr("{old}: {new} already exists").format(old=old, new=new) for old, new in later]
            break
        pending = later
    return done, errors
