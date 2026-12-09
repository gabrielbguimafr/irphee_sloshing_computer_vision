"""What an error of the processing means, and what can be done about it.

The traceback stays in the Log; :func:`advise` turns the error of a video
(or of the set-up) into a plain explanation and the actions that may fix it,
offered as buttons by the Processing page:

========================  ====================================================
action                    what the page does
========================  ====================================================
``reveal``                shows the video (or its folder) in the file explorer
``decoder``               processes this video again with another decoder
``retry``                 ticks the video again
``skip``                  leaves it out (closes the message)
``runs``                  the time window, on the Configuration page
``rois``                  the ROIs, on the Configuration page
``calibration``           the Calibration page
``one_at_a_time``         Parallel = 1, and ticks the video again
``results_folder``        chooses another results folder
``log``                   shows the error in the Log
``copy``                  copies the error
========================  ====================================================

No Qt: tested on its own. The rules look at the text of the error (type and
message) in order; the first that matches gives the advice.
"""

from __future__ import annotations

from .i18n import tr

import re
from dataclasses import dataclass, field

ALWAYS = ("log", "copy")


@dataclass
class Advice:
    title: str
    text: str
    actions: list[str] = field(default_factory=list)


# (pattern, title, text, actions) — the first match wins
RULES = [
    (r"frame \d+ does not exist|past the end|beyond the end|t_end",
     tr("The time window goes past the end of the video"),
     tr("t end (or t start) of this run is later than the video lasts. Shorten the window of this run."),
     ["runs", "skip"]),
    (r"No such file|not found: .*\.(mp4|avi|mov|mkv)",
     tr("The video file is missing"),
     tr("The file named by the video pattern of the configuration is not there (moved, renamed, a disk "
     "not connected?)."),
     ["reveal", "skip"]),
    (r"[Cc]ould not open|cannot open|failed to open|InvalidData|Invalid data|moov atom|codec|decod|PyAV|"
     r"av\.error|OpenCV.*(read|open)|end of file|truncated|corrupt",
     tr("The video could not be read"),
     tr("The file exists but its frames could not be decoded: a copy still in progress, a damaged file, or a "
     "format the decoder does not handle. Another decoder often reads it."),
     ["reveal", "decoder", "skip"]),
    (r"MemoryError|Unable to allocate|out of memory|BrokenProcessPool|ended abruptly",
     tr("Not enough memory"),
     tr("The computer ran out of memory, usually with several 4K videos processed at once."),
     ["one_at_a_time", "retry"]),
    (r"PermissionError|Permission denied|read-only|Access is denied",
     tr("The results cannot be written"),
     tr("The results folder cannot be written (no permission, read-only disk, a file open in another "
     "program such as Excel)."),
     ["results_folder", "retry"]),
    (r"[Cc]alibration|INCOMPATIBLE|templates",
     tr("The calibration cannot be used"),
     tr("The calibration is missing or was made for other ROIs or settings: calibrate again on the Calibration "
     "page."),
     ["calibration"]),
    (r"ROI|out of bounds|index \d+ is out of|outside the frame",
     tr("A region (ROI) is outside the frame"),
     tr("A ROI (or the columns of a run) goes past the edge of the video frame: draw it again on the frame."),
     ["rois", "skip"]),
]


MISSING = RULES[1]


def advise(error: str, video_exists: bool | None = None) -> Advice:
    """The advice for the text of an error ("FileNotFoundError: …", a message of the pipeline…).
    ``video_exists``: whether the video file is there (a video that cannot be opened is either
    missing or unreadable: the same error of the reader)."""
    if video_exists is False and re.search(r"[Cc]ould not open|cannot open|No such file|FileNotFoundError", error or ""):
        _p, title, text, actions = MISSING
        return Advice(title, text, list(actions) + list(ALWAYS))
    for pattern, title, text, actions in RULES:
        if re.search(pattern, error or ""):
            return Advice(title, text, list(actions) + list(ALWAYS))
    return Advice(tr("Unexpected error"), tr("Something went wrong that slosh does not know how to explain; the details "
                  "are in the Log. Try again, or send the error (Copy) with the video name."),
                  ["retry", *ALWAYS])
