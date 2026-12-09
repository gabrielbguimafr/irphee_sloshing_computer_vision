"""Set-up guide: the steps from a folder of videos to a configuration that can be processed.

A bar above the pages, shown while a configuration is being made or completed
(Home → *Process these videos* with no configuration, or with videos the
configuration does not list, or *Create a configuration* on Processing)::

    1 Videos › 2 Tank and depth › 3 Regions (ROIs) › 4 Time windows ›
    5 Results folder › 6 Save › 7 Calibration › 8 Process

Each step says what to do and what is still missing; the main window shows
the page of the step (Configuration, Calibration, Processing) and points at
the part of the form. A step is done when its check passes (the checks come
from the main window: the form of the Configuration page, then
:func:`slosh.readiness.check` on the saved file). One can go back to any
step, and forward up to the first one not done. The calibration needs the
file saved, so it comes after *Save*. *Process* opens Processing with the
videos ticked; nothing starts before the user presses Start.
"""

from __future__ import annotations

from ..i18n import tr

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout

from ..readiness import STEP_TITLES

STEPS = ["videos", "tank", "rois", "runs", "results", "save", "calibration", "process"]

HINTS = {
    "videos": tr("The videos of the series: in the pattern, {freq} stands for the frequency code (0900, 0905…). "
              "“Pick a video…” fills it in from one file."),
    "tank": tr("Inner width of the tank along the motion and depth of the still water, in mm. Both are required: "
            "nothing is assumed."),
    "rois": tr("On the frame at the right, draw the surface ROI (the window where the free surface moves) and the "
            "dots ROI (the band with the two tracking dots) with the “Draw …” buttons."),
    "runs": tr("For each run, the steady-state window: t start – t end in seconds. “Show the motion over the video” "
            "under the table helps: left click = t start, right click = t end."),
    "results": tr("Where the .dat files and the figures go (default: results/<name> of slosh). Change it if you want."),
    "save": tr("Save the configuration (.toml). The calibration is written into it, so it must be saved first."),
    "calibration": tr("On the Calibration page: mark the walls and the dots, check the still-water surface, then "
                   "“Save calibration”."),
    "process": tr("Everything is ready. Open Processing with the videos ticked; it starts only when you press Start."),
}


class SetupGuide(QFrame):
    step_requested = Signal(str)        # the main window shows the page of the step
    save_requested = Signal()
    process_requested = Signal()
    closed = Signal()

    def __init__(self, checker=lambda: {}, parent=None):
        super().__init__(parent)
        self.setObjectName("guideBar")
        self.checker = checker            # () -> {step: problem text or None}
        self.status: dict[str, str | None] = {}
        self.current = STEPS[0]
        self._timer = QTimer(self, singleShot=True, interval=300, timeout=self.refresh)

        self.title = QLabel(tr("Set-up guide"))
        self.title.setObjectName("guideTitle")
        self.buttons: dict[str, QPushButton] = {}
        steps = QHBoxLayout()
        steps.setSpacing(4)
        steps.addWidget(self.title)
        steps.addSpacing(8)
        for i, key in enumerate(STEPS):
            b = QPushButton(f"{i + 1} {STEP_TITLES[key]}")
            b.setObjectName("guideStep")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _c=False, k=key: self.go(k))
            self.buttons[key] = b
            steps.addWidget(b)
        steps.addStretch(1)
        close = QToolButton()
        close.setText("×")
        close.setToolTip(tr("Close the guide (the configuration stays as it is)"))
        close.clicked.connect(self.close_guide)
        steps.addWidget(close)

        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setTextFormat(Qt.PlainText)
        self.problem = QLabel()
        self.problem.setWordWrap(True)
        self.problem.setTextFormat(Qt.PlainText)
        self.back_button = QPushButton(tr("‹ Back"))
        self.back_button.clicked.connect(lambda: self._move(-1))
        self.next_button = QPushButton(tr("Next ›"))
        self.next_button.setObjectName("primary")
        self.next_button.clicked.connect(self._next)
        row = QHBoxLayout()
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(self.hint)
        text.addWidget(self.problem)
        row.addLayout(text, 1)
        row.addWidget(self.back_button, 0, Qt.AlignVCenter)
        row.addWidget(self.next_button, 0, Qt.AlignVCenter)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(6)
        lay.addLayout(steps)
        lay.addLayout(row)
        self.hide()

    # ------------------------------------------------------------------ state
    def start(self, title: str, step: str | None = None):
        self.title.setText(title)
        self.show()
        self.refresh()
        self.go(step or self.first_todo())

    def schedule(self):
        if self.isVisible():
            self._timer.start()

    def first_todo(self) -> str:
        return next((k for k in STEPS[:-1] if self.status.get(k) is not None), "process")

    def done(self, key: str) -> bool:
        return self.status.get(key, "?") is None

    def refresh(self):
        if not self.isVisible():
            return
        try:
            self.status = dict(self.checker())
        except Exception as e:  # noqa: BLE001 — the guide never breaks the window
            self.status = {k: tr("Could not check: {e}").format(e=e) for k in STEPS}
        reach = STEPS.index(self.first_todo())
        for i, key in enumerate(STEPS):
            b = self.buttons[key]
            state = "current" if key == self.current else ("done" if self.done(key) and key != "process" else "todo")
            b.setProperty("state", state)
            b.setText(f"{i + 1} {STEP_TITLES[key]}" + (" ✓" if state != "current" and self.done(key)
                                                       and key != "process" else ""))
            b.setEnabled(i <= reach)
            b.setToolTip(self.status.get(key) or "Done")
            b.style().unpolish(b)
            b.style().polish(b)
        self._update_text()

    def _update_text(self):
        key = self.current
        self.hint.setText(tr("Step {v} of {len} — {STEP_TITLES}: {HINTS}").format(v=STEPS.index(key) + 1, len=len(STEPS), STEP_TITLES=STEP_TITLES[key], HINTS=HINTS[key]))
        why = self.status.get(key)
        if key == "process":
            why = None if self.first_todo() == "process" else tr("Complete the steps before.")
        self.problem.setObjectName("guideProblem" if why else "guideDone")
        self.problem.setText(tr("Still missing: {why}").format(why=why) if why else tr("✓ Done") if key != "process" else tr("✓ Ready"))
        self.problem.style().unpolish(self.problem)
        self.problem.style().polish(self.problem)
        self.back_button.setEnabled(STEPS.index(key) > 0)
        if key == "save" and why:
            self.next_button.setText(tr("Save"))
            self.next_button.setEnabled(True)
        elif key == "process":
            self.next_button.setText(tr("Open in Processing"))
            self.next_button.setEnabled(why is None)
        else:
            self.next_button.setText(tr("Next ›"))
            self.next_button.setEnabled(why is None)

    # ------------------------------------------------------------------ navigation
    def go(self, key: str):
        if key not in STEPS:
            return
        reach = STEPS.index(self.first_todo())
        if STEPS.index(key) > reach:              # forward only up to the first step not done
            key = STEPS[reach]
        self.current = key
        self.refresh()
        self.step_requested.emit(key)

    def _move(self, d: int):
        i = STEPS.index(self.current) + d
        if 0 <= i < len(STEPS):
            self.go(STEPS[i])

    def _next(self):
        key = self.current
        if key == "save" and self.status.get("save"):
            self.save_requested.emit()
            return
        if key == "process":
            self.process_requested.emit()
            return
        self._move(1)

    def close_guide(self):
        self.hide()
        self.closed.emit()
