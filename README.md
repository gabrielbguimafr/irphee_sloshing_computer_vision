# slosh

Liquid *sloshing* analysis with computer vision. From videos of a rectangular
tank oscillated horizontally, `slosh`:

- tracks the tank motion with two markers (*dots*) on the wall;
- detects the liquid free surface column by column, in every frame;
- computes the liquid centre of mass (CM), horizontal and vertical;
- measures crest and trough amplitudes, the CM amplitude and the phase lag
  between the CM and the forcing, with error bars;
- writes everything to plain-text files (`.dat`), NumPy archives (`.npz`) and
  figures (`.png`).

The method follows Bäuerlein & Avila (2021), *J. Fluid Mech.* 925, A22
(reference at the end).

---

## Quick start: graphical interface

**All you need is [Python 3.10 or newer](https://www.python.org/downloads/).**
On Windows, tick *"Add python.exe to PATH"* while installing Python.

1. Get the project: green **Code → Download ZIP** button on GitHub (then
   extract it), or
   `git clone https://github.com/gabrielbguimafr/irphee_sloshing_computer_vision.git`.
2. Open the interface:

   | System | How to open |
   |---|---|
   | **Windows** | **double-click `START_GUI.bat`** |
   | **macOS** | **double-click `start_gui.command`** (first time: right-click → *Open*, if macOS asks) — or `bash start_gui.sh` in a terminal |
   | **Linux** | in a terminal, inside the project folder: `./start_gui.sh` (or `bash start_gui.sh`) |

The **first time**, the launcher prepares everything by itself: it creates the
Python environment (`.venv` folder) and installs the program and the
interface. This takes a few minutes and needs internet. **Afterwards the
window opens right away**, in about one second and without a console window.

Tip: drop an experiment folder **onto `START_GUI.bat`** and the interface
opens directly in it. With the window open, drop a folder **on the window**
(any page but Results, where a drop adds data to the plots) and Home opens
it; a dropped file opens its folder with the file selected.

**The manual** (`docs/manual/slosh_manual.pdf`, compiled from
`slosh_manual.tex`) opens from the interface: *Manual (PDF)* on the welcome
card of Home, *Manual* in the bar of an open folder, and *Help → Manual*
(**F1**, from any page). It is looked for in `$SLOSH_MANUAL`, then in
`docs/manual/` of the slosh folder, then inside the installed package
(`src/slosh/docs/slosh_manual.pdf`, copied there before building a wheel).
While there is no PDF the interface says where it is expected and how to
compile it. The blue **Manual** at the right end of the menu bar (also *Help → This
page in the manual*, **Shift+F1**, and a **?** in the configuration
library) opens the manual at the section of the page shown: the PDF has a
named destination per `\label{sec:gui-…}` (hyperref `destlabel`), and the
default PDF viewer is started at it when it can (Edge, Chrome, Firefox and
other browsers, Acrobat, SumatraPDF, Evince, Okular). Another viewer opens
the PDF at its start and the status bar names the section to look for.

**What the interface does today:**

- **Home, plan the runs (before recording).** The left column of the start
  page computes the first sloshing mode of the tank (Bäuerlein & Avila 2021:
  ω₁² = (g π / L) tanh(π h / L), f₁ = ω₁ / 2π) from the tank width L and the
  water depth h, and the frequency to set on the hexapod for each Ω:
  f = Ω f₁, rounded to 4 decimals in Hz. The list of Ω is free and may be
  irregular: single values and MATLAB-style ranges `start:step:end` (end
  included), mixed — e.g. `0.90:0.01:0.94  0.945:0.0025:0.96  0.97 0.98 1.00`.
  The table gives, for each Ω, the frequency for the hexapod, the period,
  the Ω actually run (f set / f₁, changed a little by the rounding) and the
  expected name of the video (`064_4000_0950.mp4`, the names slosh
  recognises; the name keeps Ω with 3 decimals, a warning says when two Ω
  would get the same name). *Copy the frequencies* (one per line, for the
  software of the hexapod), *Copy the table* (for a spreadsheet), *Save
  CSV…*. The inputs are remembered. On a narrow window the plan goes above
  the folders. With a folder open, the **Plan** tab does the same with the
  tank and the names of its configuration, starts from the Ω of its videos
  and marks each run *processed*, *recorded* or *to record* — to add runs,
  e.g. around the resonance (`src/slosh/planner.py`, `gui/planner_panel.py`).
- **Home, the first step: open the folder of the videos.** The start page
  begins with *Start here: open the folder of the videos* and the button
  **Open the videos folder…** (**Ctrl+O**, also *File → Open the videos
  folder…*): choose the folder with the videos of a series (for
  example `…\0_64_por_cento\4000`), or drop it on the window. Home then shows
  its videos, calibration and results, and the next step to take.
- **Home, start page: the laboratory at a glance.** With no folder open,
  Home shows every series the program knows (the library, the recent and
  the example configurations) whose videos or results are on this computer:
  - **Series**: one card each — name, depth, *processed n/N*, when it was
    last processed (*today 14:05*, *3 days ago*), its X̂ curve in small, *⚠ 2
    to do* (what, on hover) or *✓ nothing pending*, and a button with its next
    step. A click on the card opens its folder (on the Overview below); the
    last worked on come first. **⋯** on the card (or a right click) gives its
    shortcuts — only those that apply: *Show in Results*, *Process the N
    videos left…* / *Process the N videos out of date again…* (ticked on
    Processing), *Summary of the last run…*, *Full history…*, *Export the
    figures…*, *New series from this one…*, *Open the results folder*;
  - **To do in every series**: the pending items of all the series (warnings
    first), each with the button that solves it;
  - **Recent activity**: the last processing of all the series, from their
    histories;
  - **Compare the depths**: with two or more series processed, their X̂ × Ω
    curves together; a click opens them on the Results page;
  - the recent folders.

  It is read in the background (it never delays the window), again when
  coming back to it (*‹ All series* in the bar of a folder) and when a result,
  calibration or configuration is saved while it is shown. Two
  configurations writing to the same results folder count as one series.
- **Home, Overview tab.** The folder of a series opens on an overview of
  where it stands:
  - the series: name, description, depth, tank width, f₁, the runs and Ω
    range, the configuration (and ε once the Duffing fit is saved);
  - one big button with **the next step** (*Calibrate the setup*, *Process
    the 3 videos left*, *Process the free-decay video*, *Fit the Duffing
    oscillator*…), the first step of the progress strip not done; the other
    big button of the bar becomes plain there;
  - the **response curves** X̂, Δφ and Ŷ × Ω as they are now; a click opens
    that curve on the Results page (the results folder is loaded);
  - **To do**, each item with the button that solves it: videos not processed
    (*Process them…* ticks exactly those on Processing), processed with other
    settings, failed at their last run, with quality warnings, videos of the
    folder the configuration does not list (*Add them…*), names outside the
    pattern, the calibration missing or suspect, a configuration not
    complete;
  - **Recent activity**: the last lines of the processing history (*Full
    history…* opens all of it);
  - under the facts, the **shortcuts** of the series: *Show in Results*,
    *Summary of the last run…* (the table of the end of the queue, again,
    from the history: it is there after the program was closed), *Export the
    figures…* (every response curve — X̂, Δφ, Ŷ, crests, θ̂… — in one go,
    `<series>_<curve>.<format>`, drawn by the Results page with the style of
    *Save figure*: size, font, format, LaTeX look), *New series from this
    one…* (asks the folder of the new videos, then opens a new configuration
    for them with this series chosen on the bar *Start from an existing
    series*: set the depth and *Copy its settings*), *Open the results
    folder*.

  Everything is read from small files (response files, the history, the
  record in each `.npz`), again whenever the folder changes. A folder that is
  not a series (e.g. `data/`) and a dropped file open on the **Files** tab.
- **Home, Videos tab.** The videos of the folder as pictures (their first
  frame), ordered by Ω, the free decay last, each with its code, Ω and its
  state: **✓** processed, **⚠** something to look at (out of date, failed,
  quality warnings, not in the configuration — the reason on hover), **○** not
  processed yet. A dark, empty or badly framed video shows at a glance.
  Double-click opens the video; selecting tiles selects the same rows (the
  *Process* button acts on them) and a right click gives the menu of the
  rows. The pictures are made one at a time in the background, only while
  the tab is shown (about 0.4 s per 4K video), and kept in a cache of the
  user (`%LOCALAPPDATA%\slosh\thumbnails`, `~/.cache/slosh/thumbnails`, or
  `SLOSH_THUMBS`): never next to the videos; a video replaced gets a new
  picture. The tiles follow the shape of the videos (portrait or landscape).
- **Home, Files tab**: the browser of the folder. The recent folders of the start page each
  have a line such as *18
  videos + free decay · processed 18/18 ✓ · opened today 14:02* (as Home last
  read it: the card does not scan the folders, so it opens at once). It opens
  an experiment folder and shows what is inside — the
  frequency videos (with Ω), the free-decay video, the calibration and the
  results — with a type filter, search and a preview (first frame and
  metadata of a video, calibration values, content of the `.dat` files,
  figures). A strip shows where the experiment stands — *Configuration ✓ →
  Calibration ✓ → Processed 12/18 → Damping → Duffing* (green done, amber
  to finish, blue to do, grey not possible yet; the tooltip says what is
  missing) — and each step opens its page with the configuration of the
  folder (*Configuration* with none yet starts the set-up guide). Two columns
  of the table follow each video: *Config* (✓ a run of that configuration,
  *not in config*, — no configuration yet) and *Result* (date of its result,
  or —). A right click on rows (or the Menu key) offers *Process* (the
  selected videos), *Show in Results* (`.dat` files, folders, and the data
  folder of a video that has a result), *Open in file explorer* (the file
  selected in Explorer / Finder) and *Copy path* (Ctrl+Shift+C, one path per
  line for several rows). Videos whose names keep them out of every
  configuration (`exp-0970.mp4`, `exp_960.mp4`, `exp_0950 (1).mp4`, another
  prefix or format than the series…) are flagged — a warning above the table
  and *name outside pattern* in *Config* — and *Rename to the pattern…* shows
  each one with a proposed name (only when it is unambiguous and free;
  editable). **Nothing is renamed before you confirm**, and a file is never
  replaced. **Process all videos of the folder →** goes straight to Processing
  with the configuration whose videos are in that folder, every video ticked
  in the queue (also those already processed; nothing starts before *Start*).
  Select videos in the table first — Ctrl+click, Shift+click, Ctrl+A; the
  preview shows the one clicked last — and the button becomes *Process
  <video> →* / *Process N selected videos →*: only those are ticked. A
  free-decay video (`…d`) gives the damping, not a point of the response
  curve: selected alone (or the only video of the folder) the button becomes
  *Process <video> in Damping →* and opens the Damping page with it chosen
  (*Process* there starts it); selected with frequency videos it is left out
  of the queue and the dialog says so. A dialog first shows the
  configuration (several to choose from when several use these videos) and
  **where its results go** — the data and figures folders, whether they come
  from the `.toml` or were chosen in the interface, how many runs already have
  results there — with *Results folder…* to send them elsewhere — and **what
  enters the queue**: how many videos are ticked and which of them already
  have results there (processing them again replaces them). **A video is processed only
  with a configuration that lists it**: a selected video the configuration
  does not list (no time window yet) is added to it with *Add … to this
  configuration…*, and the set-up guide asks for its time window before
  Processing opens. With no configuration at all, the **set-up guide** makes
  one (below).
- **Configuration** edits the `.toml` of a test series in a form (details below).
- **Calibration** marks the walls and the dots on a frame, sets the scale and
  the still-water surface, and writes `calibration.json` (details below).
- **Processing** runs one or more videos with live feedback (details below).
- **Results** plots the `.dat` files interactively, with overlay of several
  folders/files (details below). **Tables from elsewhere** — `.dat`, `.txt`,
  `.csv` (also `;` and decimal comma, as Excel saves them in Portuguese) or
  Excel `.xlsx` (no extra package) — go on the same plots: add or drop the
  file (or *Show in Results* on Home) and a dialog shows its first rows and
  proposes the curves (x columns such as *Omega*, *f/f1*, *time* each take
  the columns on their right; *err*/*std* is the error bar). Choose X, Y,
  error and legend per curve, the plot — its own, or a slosh response curve /
  time series to compare with (the one shown is proposed) — markers or line,
  and factors for the units. Right click on the entry → *Columns and plot…*
  changes it later. **Export data…** writes the curves of the plot shown to
  `.csv`, `.xlsx` or `.dat` (to plot them elsewhere, or edit and load back).

### Configuration library

Each test series has its own configuration (one per depth, fill level, dye,
camera position…). **Library…** on the Configuration page, or **File →
Configuration library…** (Ctrl+L), lists every saved configuration with what
tells them apart: description, water depth, runs and videos found, filter,
calibration (slosh, MATLAB or none) and date. Search by any of them.

- **Open** (or double-click) edits it on the Configuration page; **Use in
  Processing** loads it there.
- **Duplicate…** makes a new configuration from the selected one: new name
  and description, and optionally **another water depth**. The copy keeps
  the setup (ROIs, detection, runs) and gets its own results folder; at the
  same depth it keeps the calibration, at another depth it must be calibrated.
- **Import MATLAB parameters…** turns MATLAB parameter files (BLOCK 0 of
  V12, e.g. `064 1150 DADOS.txt`) into configurations (details in section 3).
- **Move to recycle bin** removes one (results and calibration are not
  touched; it can be restored).

The library is a folder of `.toml` files: by default `configs/` of this
repository, or any other folder chosen with *Change…* (a shared drive, for
example). The configurations of the open experiment folder and the recently
used ones are listed too. The repository ships no configuration: each user
makes the configurations of their own series, which stay on their computer
(`configs/` is ignored by git). Make them with the set-up guide, with *New…*
(a template with comments), with `slosh new <folder of videos>` in a terminal, or
with `slosh import-matlab` from the MATLAB
parameter files; each one needs a slosh calibration before it is processed.

### Set-up guide: from a folder of videos to a configuration that can be processed

Nothing is processed without a complete configuration. When one is missing
(Home → *Process these videos* with no configuration, *Create a
configuration…* on Processing) or incomplete (*Fix: … →* on Processing, a
video the configuration does not list), a bar above the pages takes you
through the steps:

**1 Videos › 2 Tank and depth › 3 Regions (ROIs) › 4 Time windows ›
5 Results folder › 6 Save › 7 Calibration › 8 Process**

Each step shows its page (Configuration, Calibration, Processing), points at
the part of the form (highlighted) and says what is still missing; a step is
done when its check passes (✓). One can go back to any step, and forward up
to the first one not done. The tank width and the water depth of a new
configuration are **not set** until you give them (no silent default), and
its ROIs must be drawn on the frame and fit inside it. For the time windows,
*Show the motion over the video* (under the runs table) plots how much the
liquid (surface ROI) and the tank (dots ROI) move along the video of the
selected run — about one point per second, 10–30 s to compute: the steady
state is where the liquid curve is flat; **left click = t start, right click =
t end**, and the frame of that moment is shown. A run added (*Find videos*,
*Add … to this configuration…*) starts with **the whole video** as its window
(0 to its length), and times left empty are saved as the whole video too
(the status line says which runs): the configuration can be saved and
processed at once, and the window narrowed later. The calibration comes after
*Save* (it is written into the saved file). *Open in Processing* opens the
queue with the videos ticked; nothing starts before you press **Start**.

### Configuration page

Everything of the `.toml` (section 3) in a form, without a text editor:

- **File** (top): choose a configuration (the same list as on Processing),
  *New…* (from a template with comments), *Open…*, *Revert*, *Save as…* and
  *Save* (Ctrl+S). *Save* first checks the configuration exactly as
  `slosh run` reads it: if something is wrong, nothing is written and
  **every** problem is listed at once (each bad cell of each run row, a
  missing or out-of-range value…), so the form is fixed in one go. The list
  opens in a floating window (it can be moved, resized and closed while the
  form is fixed, and scrolls when long); the first problem stays under the
  form with *Show the problems* to open the list again.
  `slosh run` and `slosh doctor` also report every problem of a file
  together. The comments and the layout of the file are kept: only the
  values that changed are rewritten. A saved configuration is used by
  Processing right away. *Edit…* on the Processing page opens the same file
  here.
- **Undo / Redo** (↶ ↷ in the top bar, **Ctrl+Z** / **Ctrl+Y** or
  Ctrl+Shift+Z): every change of the form is a step — a field, a ROI drawn
  on the frame, a cell of the run table, the settings copied from another
  series. In a text or number field, Ctrl+Z first undoes the typing of that
  field; then the form. The tooltip of the buttons says what the step
  changes. Undoing back to the file as saved clears the *Save •* mark.
- **A new series from one already set up.** While a new configuration is not
  saved, a bar offers *Start from an existing series*: choose one (same tank
  and camera), its water depth for the new series, and *Copy its settings*.
  Copied: tank, ROIs, detection and filter, reading, outputs and the
  calibration choices. The new configuration keeps its name, its videos and
  its results folder. The runs are the frequencies of the new videos: those
  the base series had keep their time windows, the others are listed to be
  filled in, and the base frequencies without a video here are reported.
  Never copied: the calibration itself (new videos need their own). Then
  check the surface ROI on the frame of the new videos (with another depth
  the water line moves) and calibrate. Ctrl+Z undoes the copy.
- **Videos and results**: the video pattern (*Pick a video…* turns one of
  the videos into the pattern with `{freq}`) and **where the results go**:
  *Choose folder…* (creates `data/` and `figures/` inside), *slosh results/*
  (the `results/<name>` folder of this repository) or the two folders one by
  one. Paths are written relative to the `.toml`. When Processing redirects
  this file to another folder (*Results folder…* there), a note says so here.
- **Tank and regions**: tank size and the two ROIs. On the right, a frame of
  one of the videos (choose the video and the frame number):
  - *Frame and ROIs*: the whole frame with both ROIs; *Draw surface ROI* /
    *Draw dots ROI* and a rectangle dragged on the frame set them. When the
    surface ROI is drawn with another top, `y_max_search` (rows from the top
    of the ROI) and those of the frequencies move by the same amount, so the
    limit stays on the same row of the video (a value of the whole ROI height
    or more stays "the whole ROI"); the status line says so and Ctrl+Z
    undoes it all. Typing in the fields does not move them.
  - *ROI view (as processed)*: the surface ROI with the detection run on
    that frame with the settings of the form, also before saving — the same
    drawing as the Processing animation (liquid, surface, walls, columns,
    `y_ref`, dots, CM), and how much of the width has a surface. *Show the
    filter channel* shows the grey levels the filter works on (the surface
    should be a clear edge), handy to compare filters and decoders. It
    imitates the processing once it follows the surface; the *Replay* of the
    Processing page shows the real frame-by-frame result. Without a
    calibration the whole ROI is searched and no walls or CM are drawn.
    The ROI fills this view, so it is also where the surface ROI is
    adjusted finely: *Draw the surface ROI here* and a rectangle dragged
    inside the view set the surface ROI (in pixels of the video;
    `y_max_search` keeps its row of the video; when the video shown has
    its own x range in the runs table, that range is the one changed).
    *Set y_max_search here* and a click on a row set `y_max_search` (of
    that frequency when it has its own). Esc cancels, Ctrl+Z undoes, and
    the pixel under the pointer is shown in the coordinates of the video.
  - **Zoom** in both views, as in the calibration: the wheel zooms around
    the pointer (up to ×40), dragging with the right or middle button (or
    the left one when nothing is being drawn) moves the image, a
    double-click shows the whole image again. Zoom in on a corner, then
    draw the rectangle: it is placed to the pixel. Another frame of the same
    video keeps the zoom.
- **Surface detection**: filter (channel and direction, with its
  description), threshold, liquid/air colours for `color_*` (*From
  calibration* copies the ones measured at rest), search window,
  `y_max_search`, wall margin, dot enhancement.
- **Video reading and outputs**: decoder, reading mode, *Parallel videos*
  (how many videos are processed at the same time: *auto* = from the cores
  and the memory of each computer, or a number that applies on every
  computer processing this series; `[processing] jobs`), error bars, files
  and figure prefix.
- **Calibration**: the `[calibration]` section of `slosh calibrate`.
- **Runs**: one row per video with t start / t end, the optional
  per-frequency `y_max_search` and narrower x ROI, Ω, and whether the video
  exists. *Find videos* adds a row for every video of the pattern.

The **ⓘ** next to the detection and reading settings explains them: a
one-line summary on hover, and on a click a panel with the details — every
filter with what it measures and when to use it, the decoders and how much
they differ (measured on 4000/0960), threshold, search window, wall margin,
dot enhancement, reading mode, error bars. The panel highlights the option
currently selected.

Leaving the program (or opening another file) with unsaved changes asks
first.

### Calibration page

The same calibration as `slosh calibrate` (section 2), on the frame:

1. **Frame with the tank at rest**: a video of the series and a frame number
   (default: `[calibration] wall_video` / `wall_frame`). The wheel zooms where
   the mouse is, dragging moves the image, **F** fits the surface ROI.
2. **Points**: *Left wall*, *Right wall* (inner edges), *Left dot*, *Right
   dot* — choose one and click it on the frame; the next missing point is
   chosen by itself and × removes a point. *Snap dots to their centre* (on by
   default) moves a click onto the dark centre of the dot (the blob detector
   of the tracking); *Snap walls to the edge* onto the strongest vertical
   edge nearby. The points of the calibration in use are shown when the page
   opens, so it can be checked or redone. **Undo / Redo** (↶ ↷, Ctrl+Z /
   Ctrl+Y): each click is a step, and so is each choice (scale, still water,
   centre, rest frames).
3. **Scale**: from the **walls** (tank width `[tank] width_mm` ÷ distance
   between the inner walls — recommended), from the **dots** (real dot
   distance ÷ their distance in px) or a **fixed** value. The three values
   are shown live while marking, with their differences.
4. **Still-water surface (`y_ref`)**: *Detect at rest* (recommended) finds it
   on the last frames of the free-decay video with the algorithm of the
   processing; *Mark by hand* uses a row clicked on the frame (the detected
   value is still reported for comparison).
5. **Run** works in the background (Cancel stops it) and shows the new values
   next to those of the calibration in use (y_ref, tank centre at rest, wall
   offsets, scale), the frames with both dots, the colours at rest, and draws
   the median profile, `y_ref`, the centre and the columns on the frame
   (*Show the first rest frame* puts the decay video inside the ROI).
6. **Save calibration** writes `calibration.json` + `calibration_check.png`
   where the configuration expects them (Processing uses it right away), and
   — unless unticked — the settings used to `[calibration]` of the `.toml`
   (comments kept). Changing a point after running asks to run again.

**What a calibration leaves on disk.** `calibration.json` (walls, dots, scale,
rest state, and the clicked points, which come back when the page is opened
again) and `calibration_check.png`, in the data folder of the results
(`[paths] calibration` to put it elsewhere); the choices of the page in
`[calibration]` of the `.toml` (videos, frame, rest frames, scale, centre);
and, for each video processed, a copy of the calibration it used in
`data/history/calibration_<fingerprint>.json`. Saving again replaces
`calibration.json` after asking.

**Clear calibration…** (top bar) starts again from nothing after a bad
calibration: `calibration.json` and `calibration_check.png` go to the recycle
bin (restorable from there; when that is not possible, it asks before deleting
them for good) and the points are emptied. The `[calibration]` settings stay,
and so do the `history/` copies, so the results already computed still say
which calibration they used. Processing then needs a new calibration.

**Check of the calibration in use.** On every frame shown, the calibration in
use is drawn over it (dark blue, dashed: walls, dots at rest, still water,
centre; *Calibration in use* in the bar switches the drawing) and checked
against what the frame shows (green: the edges of the walls, the dots, the
still water found there). The verdict — *Calibration in use: ok* or
*suspect* — is in the top bar and, with the reasons, under the title:

- walls taken from MATLAB's `offsets_paredes.mat` instead of being marked on
  this setup;
- a fixed scale or the scale of the dots more than 0.5 % from the scale the
  walls give;
- a wall more than 3 px from where the calibration puts it, the dots not at
  their distance at rest (± 4 px: the camera moved or zoomed), the still
  water more than 6 px from `y_ref`;
- ROIs or dot enhancement other than those of the calibration.

A frame where the tank is a few pixels from rest (the first frames of a
forced video) is accounted for: the walls are compared with the tank where
the dots put it. Nothing is corrected: *suspect* means make the calibration
again. The Processing page shows the same verdict (from the files only) on
its calibration chip.

### Processing page

1. **Configuration** (top): pick the `.toml` of the series. The list offers
   the configs of the open folder, the recently used ones and those in
   `configs/`; the one whose videos are in the folder opened on Home is
   selected automatically. **A configuration of other videos is never loaded
   on its own**: for a folder of videos that no configuration uses, the page
   stays empty with *Create a configuration…* (the set-up guide); at start-up
   the configuration used last time is loaded, never an example. **Start is
   blocked while the configuration is incomplete** (tank width or water depth
   not set, an ROI not drawn or outside the frame, no calibration or one made
   for other ROIs): *Not ready: …* says why (all the reasons on hover) and
   *Fix: … →* opens the set-up guide at that step. `slosh run` refuses an
   incomplete configuration the same way. The chips below say whether every video was found,
   whether the calibration is usable and where the results go (click
   *Results* to open that folder; *Results folder…* → *Save the results in
   another folder…* saves the results of this configuration elsewhere, with
   `data/` and `figures/` inside, without editing the `.toml` or touching the
   videos — remembered per configuration, and *Save the results in the folders
   of the configuration file* undoes it). *Open in editor* + the reload button let you
   edit the file and read it again.
2. **Queue** (left): every run of the config, with Ω and its state. Tick the
   videos to process (*All*, *None* or *Not processed* help). States:
   *Waiting #n*, *Running x %*, *Done*, *Failed*, *Stopped — restarts from
   the beginning* (it stays ticked; nothing of the interrupted run is kept),
   *Video not found*. Videos can be ticked or unticked while the queue runs.
   A finished video leaves the queue (tick it again to redo it). The *Log*
   panel shows the same messages as `slosh run`. **A video that fails** gets a
   message above the queue that says what happened in plain words and offers
   what fixes it, as buttons: *Show in file explorer*, *Try another decoder*
   (for this video only; the configuration is not changed), *Edit the time
   window*, *Edit the ROIs*, *Open Calibration*, *One video at a time*,
   *Another results folder…*, *Try again*, *Skip*, plus *Show in the log* (the
   traceback) and *Copy the error*. For example: a video that cannot be
   opened is *missing* (moved, a disk not connected) or *could not be read*
   (a copy in progress, a damaged file: another decoder often reads it); a
   window past the end of the video, too little memory, a results folder
   that cannot be written, a calibration that cannot be used. The message
   goes away when the video is processed, or with ×. **Outdated results**: every
   video saved records the settings it was processed with (in its
   `result_<f>.npz`: ROIs, time window, tank, filter and detection, decoder,
   tank centre, analyses, error bars, the calibration file, and whether only
   a few frames were processed). When the configuration or the calibration
   changes, the videos processed with other settings show *Not selected ·
   outdated* with what changed on hover, a chip *N videos outdated — tick
   them* appears, and *Outdated (N)* among the selection buttons ticks only
   those. Results saved before this record existed are not judged. While the queue runs, the
   line above the list gives the **time left of the whole queue** (*about
   12:30 left*). A video whose frames go wrong is marked **⚠** — live, while
   it is processed, and after it is done (*Done ⚠*) — with the reasons on
   hover; see *Quality* below.
3. **Animation** (centre): the frame animation (same drawing as MATLAB's
   `MOSTRAR_FRAMES`). With the rotation analysis on, the lines of the tank
   turn with it: the walls, the detection limits and the tank centre lean by
   the angle of the tank, the still-water line of the calibration turns with
   it, the line of the dots is drawn dashed (its angle relative to rest is θ)
   and the caption gives θ (*θ = —* in a frame where a dot was rebuilt). The
   dotted magenta line (centre at rest) stays vertical: it belongs to the
   laboratory.
4. **Panels** around the animation: *Queue*, *Log*, *CM X*, *Tank*, *Angle θ*
   and *CM Y* (live traces of the horizontal centre of mass, of the tank
   position — the forcing, measured from the dots —, of the tank angle and of
   the vertical centre of mass; CM Y is off by default, Angle θ is shown only
   for a configuration with the rotation analysis on) and *Information* (current file, frame and
   frames left, speed, estimated time of the video and of the queue — with
   the clock time it ends —, position in the queue, quality, last result,
   progress bars).
   - Drag a border between panels to make them bigger or smaller.
   - Drag a panel by its title to another side, or onto another panel to
     stack them as tabs.
   - The × closes a panel; the *Panels* menu (bottom bar) opens it again.
   - *Animation only* (in the *Panels* menu, **F11**, or a double-click on the
     animation) hides every panel; the same again brings the same panels back.
   - *Restore the default layout* (in the *Panels* menu) undoes everything.
   - The layout is remembered between sessions.
5. **Replay** (bar under the animation): every frame of the animation is
   recorded, so you can go back and forward in the videos processed in this
   session, also while the next frames are still being processed.
   - Drag the slider, or use ◀ / ▶ (or ← / → after clicking the animation;
     Shift = 10 frames). ▶ plays the recording at 0.1×–4× the real speed.
   - The list on the left chooses the video (stopped and failed videos are
     kept too, named *· stopped (partial)* / *· failed (partial)*: useful to
     see where the detection went wrong).
   - The *CM X*, *Tank*, *Angle θ* and *CM Y* panels follow the slider: they show the 10 s
     around the replayed frame, with a cursor on it (the part after the
     cursor is fainter). Clicking or dragging on a CM plot jumps the video to
     that instant.
   - *● Live* goes back to the frame being processed (and the CM plots to the
     live traces).
   - The recordings are **temporary**: they live in a folder of the system
     temporary directory (`slosh-replay-cache`), take ~40 MB per 1800-frame
     video and are deleted when the program closes (the bin button deletes
     them earlier; folders left by a crash are deleted at the next start).
     Above 6 GB the oldest are dropped. They are not results and are never
     written to the data folder.
   - *Replay* in the bottom bar switches the recording off (it costs ~3 ms
     per frame).
6. **Bar** (bottom):
   - *CM X motion*, *Tank motion*, *Tank angle* (only with the rotation
     analysis), *CM Y motion* (= their panels) and *Frame
     animation* choose what is shown, and can be changed while processing. They do not change the
     results: everything is always computed and saved. Turning *CM Y* on makes
     room by reducing CM X and Tank (the three share the same height; the
     animation keeps its size); turning it off gives the room back.
   - *Frames* limits each video for a quick test (*all* = the whole time
     window of the config).
   - Videos processed at the same time: *Parallel videos* of the
     configuration (Configuration page, *Video reading and outputs*;
     `[processing] jobs`), shown on the chip of the configuration (*parallel
     auto*). After a memory error, *One video at a time* sets 1 for this
     session only. With several running, the queue shows the % of
     each one; the animation, the CM traces and *Information* follow the one
     marked ◉ — **double-click** another running video to follow it. Pause and
     Stop act on all of them; *Next frame* is for one video at a time.
   - *Notify*: when the queue ends and the window is not in front, a Windows
     notification (*2 videos processed · 1 with quality warnings*; a click
     brings the window back) and the taskbar button flashes. The taskbar
     button always shows the progress of the queue (yellow when paused, red
     after a failure).
   - *Summary* opens again the summary of the last run (below).
   - *Start*, *Pause*/*Resume*, *Next frame* (while paused) and *Stop*.

**Quality.** Every frame says what had to be rebuilt or was lost in it: a dot
rebuilt from the other, no dot at all (tank position held), the surface lost
(no CM) or the previous profile kept by the temporal check. Counted over the
video, they give the *Quality* line of *Information* (*ok so far*, or the
warnings) and the ⚠ of the queue when a count goes over its limit: a dot
rebuilt in more than 5 % of the frames, no dot in more than 1 %, the surface
lost or kept in more than 5 % (nothing is said before 60 frames). The
warnings are also written in the *Log* at the end of the video. They do not
change the results: they say which videos to look at (replay) or to record
again.

**Summary at the end of the queue.** When the queue ends, a window lists the
videos of the run: Ω, status, X̂, Δφ, Ŷ (and θ̂ with the rotation analysis),
processing time and the quality warnings or the error. Videos with a warning
or a failure come out coloured. *Show in Results* opens the Results page;
*Copy table* copies it (tab separated) for a spreadsheet. It does not pop up
after *Stop*, and can be switched off (tick box in the window); *Summary* in
the bottom bar opens it again.

The files written are the same as with `slosh run`. When only some
frequencies are processed, the rows of the response curves
(`response_*.dat`) are **merged** (here and in `slosh run`): the rows of the
processed frequencies are replaced, the rows of the others are kept, the
rows stay in Ω order, and the response figures are redrawn from the merged
files. *Stop* interrupts the
current video without saving it; videos already finished keep their results.
It is also checked before and after a video is opened (a 4K file takes a few
seconds), so a Stop pressed meanwhile does not wait for the first frame.
Whatever ends the processing (end of the queue, Stop, an error outside a
video, a child process that dies), no video is left *Running*: an
unfinished one goes back to *Stopped*, or to *Failed* with the error, which
is also written in the *Log*.

Closing the window while processing asks first — and every other question
(unsaved configuration or calibration) comes before anything is stopped, so
answering *No* or *Cancel* leaves the processing running. After that the
window stops the processing, waits for it to really end without freezing,
and closes itself.

### Results page

- **Loading data.** There are several ways to bring data in:
  - *Add folder…* loads a result folder, with slosh names or the MATLAB
    `dados_*.dat` names. A folder without `.dat` files (e.g. the experiment
    folder, or a series folder of `results/`) adds each of its sub-folders
    that has some, e.g. `data`, or the MATLAB `dados_brutos`.
  - *Add files…* loads single `.dat` files; each one becomes its own entry.
  - Files and folders can also be dropped onto the page.
  - On Home, *Show in Results* sends the selected `.dat` file or folder.
  - After every video finished on the Processing page, its output folder is
    loaded or refreshed **automatically**. The *Show results* button jumps
    to this page.
- **Overlay.** Every ticked entry is drawn on the same axes, so you can
  compare depths, Python vs MATLAB, or several frequencies.
  - Double-click an entry to rename it (the name goes into the legend).
  - Right-click it to change its colour or remove it.
  - *Clear all* empties the page.
- **Choosing the plot.** The band above the plot, *What to plot*, changes
  what the graph shows:
  - three buttons for the kind of plot: *Response curves* (all
    frequencies, × Ω), *Time series* (one frequency, × time) and *Tables*
    (other files); a kind without loaded data is greyed out;
  - the list next to them holds the plots of that kind, and ◀ / ▶ go to
    the previous / next one. Each kind remembers the plot last shown.
  - The row under it, *Show:*, holds the display options of the plot
    shown (error bars, peaks, align start, legend, difference).
- **Plots.**
  - Response curves × Ω: phase lag, X̂, Ŷ, crests/troughs, wave height,
    crest/trough in mm, mean |ΔX| and |ΔY|. Error bars are optional.
  - Time series per frequency: CM X, CM Y, tank, amplitude at the walls,
    crests/troughs and the hysteresis loop. Tick the frequencies on the left.
    *Align start* starts every curve at t = 0.
  - *Free surface η(x, t) — space-time*: the profile of one video as a map,
    position along the tank × time, coloured by ζ = η − h (red above the mean
    level h, blue below; white where the surface was not detected). It is
    read from `result_<f>.npz` (position in mm, time in s), or from
    `eta_profile_<f>.dat` / MATLAB's `dados_eta_perfil_<f>.dat` (position as a
    fraction of the width). Hovering gives ξ, t, ζ and η. One frequency at a
    time (the first ticked).
  - *Free surface profile η(x) — one instant*: the free surface of one frame
    as a continuous curve, along the tank from 0 to L (the axis only says 0
    and L). The detection gives one sample per pixel column with heights in
    whole pixels, a staircase: the curve goes through the centre of each
    step with a monotone cubic (PCHIP, no overshoot), so it stays within one
    pixel of the samples. It only covers the part where the surface was
    detected: nothing is extrapolated towards the walls (meniscus, wall
    margin); a gap inside is bridged and drawn dashed. *Instant* chooses the
    frame (← / → one frame, Page Up / Down ten), *Detected points* shows
    the samples under the curve, the dotted line is the mean level h.
    *Export data…* writes the curve (x / L, η) and the samples of that
    instant.
  - Any other `.dat`: column 1 is used as x.
- **From a point to its video.** A click on a point of a response curve opens
  a menu for that frequency: its CM X / CM Y / tank series, the hysteresis
  loop, η(x, t), the *Replay in Processing* (videos processed since the program
  was opened, with the configuration loaded there) and *Open the video* (in the
  system player). *← back* returns to the response curve.
- **Difference.** With two or more entries, *Difference to* + an entry adds a
  panel under the plot: every curve minus the same curve of the reference
  (same frequency, same sub-curve; a table from elsewhere against the only
  curve of the reference). The reference is interpolated at the x of the
  other curve, never extrapolated; error bars combine as √(e₁² + e₂²). Below
  the plot: points compared, mean, rms (also as % of the reference) and max
  |Δ|. Useful for Python × MATLAB, two depths, a repeated series or a paper.
- **Reading values.** Move the mouse over the plot: the nearest point is
  marked and its values are shown (Ω or t, value ± error, file).
  - *Peaks* marks one maximum ▲ and one minimum ▼ per cycle. Below the plot
    it gives their count, mean, spread (σ), the semi-amplitude and the period.
  - The magnifier tool zooms into a box, and *Home* goes back to the full
    view.
  - *Save figure…* asks the size and the look first. Presets:
    *Screen / report*, *Article — one column (8.6 cm)*, *Article — two
    columns (17.8 cm)*, *Thesis — page width (15 cm)* and *Slides — 16:9*.
    Width and height (cm), font (sans serif, *LaTeX look* = Computer Modern,
    or Times) and its size, format (PDF, SVG, EPS — text kept as text — or
    PNG with its dpi), title (off for an article: the caption says it),
    legend, and keeping the current zoom can all be changed; editing a
    preset makes it *Custom*, and the last choice is remembered. The LaTeX
    look needs no TeX installation (Matplotlib's own Computer Modern). Markers
    and lines get thinner on a narrow figure.

**Moving around.**

- **Sidebar with the steps of the folder.** With an experiment folder open,
  each step shows where it stands, as the strip of Home: ✓ done, ⚠ to finish,
  ○ to do, – grey when not possible yet (what is missing on hover;
  *Processing 12/18* counts the videos). It follows every result,
  calibration or configuration saved. A grey step can still be opened: its
  page says what it needs. **Ctrl+1 … Ctrl+7** go to the seven pages.
- **Command palette** (**Ctrl+K**, *Go → Go to…*): a search over the pages,
  the menus, Start / Stop, the selection buttons, the plots of Results, and
  for every video of the configuration (type `0960`) its line in the queue,
  CM X series, η(x, t), replay and video file; also the recent folders and the
  configurations. Accents and case do not matter; Portuguese and French words
  find the pages (*calibração*, *amortecimento*, *résultats*). Enter runs, Esc
  closes.
- **Where you left off.** Closing remembers the page, the folder of Home and
  the Results page (entries with names, colours and table columns, plot,
  frequencies ticked, options); the next start reopens them, unless a folder
  is given on the command line or dropped on the launcher. What no longer
  exists is left out and named in the status bar.
- **Keyboard shortcuts**: *Help → Keyboard shortcuts* (**Ctrl+/**) lists them
  by page, with a filter.

The default theme is dark; **View → Theme** switches to light or to following
the system theme (the choice is remembered).

**Language.** The interface is in English, Brazilian Portuguese or French:
by default the language of the system (any Portuguese → Português (Brasil),
any French → Français, any other language → English). **View → Language**
chooses another one; it applies at the next start (the program offers to
restart). The plots and saved figures follow the interface; the technical log
of the processing and the command line stay in English. `SLOSH_LANG=pt_BR`
(or `fr`, `en`) forces a language when nothing is chosen in the menu.
The translations are `src/slosh/locale/pt_BR.json` and `fr.json` (English
text → translation). After changing texts of the interface, run
`python tools/i18n_update.py` (adds the new texts, removes the old ones;
`tests/test_i18n.py` fails while one is missing) and
`python tools/i18n_layout_check.py` (on the real screen, not offscreen: lists
every text that does not fit, in the three languages).

### Damping page

Damping of the first sloshing mode, measured **only on the free-decay videos**
(`…d`: the motor stops and the liquid oscillates freely; Bäuerlein & Avila
2021, §3.3, figures 6–7). The forced runs have no decay and are not used.

- **Free decay.** After the motor stops the CM decays as
  C·exp(−δ₁t)·cos(ω₁t). The page finds the stop in the tank motion (or takes
  the time you give), leaves out a short transient (breaking waves) and the
  peaks below a noise floor, and fits ln|peak| against t: δ₁, γ₁ = δ₁/ω₁, R²,
  peaks and troughs separately, and the spectrum of the decay (peak at ω₁).
  The decay videos (`…d`, e.g. `064_4000_1000d.mp4`) are processed over their
  whole length with **Process** (the series go to the data folder as
  `cm_x_1000d.dat`…; no response curve is touched). *Other video…* processes
  any video as a decay: a name that does not end with `d` (a forced run, no
  decay) is warned about first, and the result is saved under the decay code
  (`…d`), so no forced-run series is overwritten.
- **Keulegan's** laminar boundary-layer estimate (the lower bound) when the
  tank breadth perpendicular to the motion is given (`[tank] breadth_mm`, or
  the field of the page).

Tabs: *δ₁ vs Ω* (paper figure 7a: one point per decay video, at the Ω of the
forcing before the stop, their mean as a red line, Keulegan), *Decay* (figure
6b: X/w against t/T with the envelope), *Log fit* and *Spectrum* (figure 7b).
*Compare with…* overlays another folder, e.g. the MATLAB `dados_brutos`.
*Save tables* writes `damping_decay.dat`. Same on
the command line: `slosh damping <config> [--process-decay 1000d] [--save]`.

### Duffing page

The Duffing oscillator of Bäuerlein & Avila (2021, eq. 4.9),
X'' + 2γ₁X' + X + εX³ = c₁AΩ²cos Ωt, fitted to the response curve X̂(Ω) of
the CM. Harmonic balance gives a cubic in u = X̂²,
(9/16)ε²u³ + (3/2)ε(1−Ω²)u² + [(1−Ω²)² + (2γ₁Ω)²]u − (c₁AΩ²)² = 0, whose
positive roots are the branches (lower, upper, unstable).

- **ε and γ₁ are fitted together** (the height of the peak, X̂ ≈ c₁A/2γ₁, is
  set by the damping; a fixed free-decay γ₁ would push its error into ε). γ₁
  can also be fixed (default: the free-decay γ₁ of the folder).
- Implicit residual (the cubic at the measured points, no branch to choose),
  many starting points, **95 % interval of ε** from the Jacobian.
- **When no valid fit exists, a message says why**: too few points, the
  optimiser did not converge, a parameter on its search limit, the model
  missing the points (mean error > 15 %), or ε not determined by the points
  (its 95 % interval includes 0 — e.g. near the critical depth, where the
  response is almost linear).
- Forcing amplitude A: `[tank] forcing_pct` of the configuration (e.g.
  0.64), else the median measured on the tank (the measured range is shown).
- Untick points to leave them out. Tabs: *Response curve* (points, branches,
  unstable branch, linear ε = 0 curve, backbone Ω² = 1 + ¾εX̂²) and *Phase*
  (measured against the model, as a cross-check). *Save result* writes
  `duffing_fit.dat`. Command line: `slosh duffing <config> [--forcing 0.64]
  [--gamma 0.0084] [--save]` (exit code 2 when there is no valid fit).

Same numbers as the MATLAB `FIT_EPS_ALTURAS.m` (A = 0.64 %): 400 mm
ε = −60.4 ± 4.2 (softening), 146.5 mm −5.9 ± 1.9, 115 mm +3.6 ± 1.6
(hardening); 125 and 135 mm: no valid fit (ε compatible with 0); 90 mm: mean
error 15.1 % > 15 %.

On 064_4000 the decay gives δ₁ = 0.064 1/s (γ₁ = 8.2 × 10⁻³; paper:
0.065 1/s, 8.4 × 10⁻³); the forced runs give γ_eff ≈ 7.5 × 10⁻³ at small
amplitude, rising to 1.2 × 10⁻² at the response maximum.

**If something goes wrong:**

| Situation | Solution |
|---|---|
| "Python 3.10 or newer was not found" | install Python (link above) ticking *Add python.exe to PATH* |
| Error during the first installation | check the internet connection, delete the `.venv` folder and run the launcher again |
| You want to force a reinstall | delete the `.venv` folder and run the launcher |
| Unexpected error while the interface is open | it is shown in a dialog with the details; the program stays open |

---

## Where slosh keeps its files

On the first run (interface or `slosh` command) slosh creates its
**workspace**: a `configs/` folder (the configuration library) and a
`results/` folder (default place of the results), each with a short README.
Nothing is overwritten; deleted folders are created again at the next start.

| How slosh runs | Workspace |
|---|---|
| from its own folder (clone or zip, `START_GUI.bat` / `start_gui.sh`) | that folder: `configs/` and `results/` next to the code |
| installed with pip, or its folder is read-only | `slosh` in the documents folder of the system |
| environment variable `SLOSH_HOME` set | that folder (e.g. a shared drive) |

Documents folder: Windows — the *Documents* folder (also when it was moved,
e.g. to OneDrive); macOS — `~/Documents`; Linux — `XDG_DOCUMENTS_DIR`
(`~/.config/user-dirs.dirs`), else `~/Documents`, else the home folder.

The result folders of a configuration (`[paths] output_data`,
`output_figures`) are created and checked **before** a video is processed:
a folder that cannot be written stops at once with a message, not after
minutes of processing. Paths in a `.toml` are relative to the `.toml` and
use `/`; `~` is the home folder on every system, and a file written on
Windows with `..\videos\…` also opens on macOS / Linux (an absolute
Windows path such as `D:\videos` is reported as such there). The settings of
the interface are kept by Qt where each system expects them, and the replay
cache in the temporary folder of the system.

## Manual installation (command line)

For command-line processing or development. If you already used the launcher
above, the `.venv` environment exists: skip to "activate the virtual
environment".

Requires **Python 3.10 or newer**.

```bash
git clone https://github.com/gabrielbguimafr/irphee_sloshing_computer_vision.git
cd irphee_sloshing_computer_vision
python -m venv .venv
```

Activate the virtual environment:

```bash
# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate
```

Install the package:

```bash
pip install -e .
```

This installs the dependencies (NumPy, SciPy, OpenCV, PyAV, Matplotlib) and the
`slosh` command. To check:

```bash
slosh --help
```

For development, also install `pytest` and run the tests. They use synthetic
images and need no video:

```bash
pip install -e ".[dev]"
pytest
```

The interface can also be installed and opened manually, with the environment
activated:

```bash
pip install -e ".[gui]"
slosh-gui
```

(or `slosh gui <folder>`, or `python -m slosh.gui <folder>`).

---

## Command-line usage

```bash
slosh run configs/my_test.toml                    # every frequency
slosh run configs/my_test.toml --freq 0960 0970   # only some (the other rows of response_*.dat are kept)
slosh run configs/my_test.toml --freq 0960 --replace-summary   # response curves with this run only
slosh run configs/my_test.toml --max-frames 300   # quick test
slosh run configs/my_test.toml --show-frames      # window with the frame-by-frame detection
slosh run configs/my_test.toml --filter Lab_b_rise --decoder auto   # try another filter / decoder
slosh run configs/my_test.toml --output D:/sloshing/test1   # results in D:/sloshing/test1/data and /figures
slosh run configs/my_test.toml --jobs 3           # 3 videos at the same time (default: auto)
slosh bench configs/my_test.toml                  # measure the best number of parallel videos here
slosh filters configs/my_test.toml                # rank the filters and decoders on the videos
slosh new D:/videos/064_4000 --width 500 --frame  # a configuration from a folder of videos
slosh plan 0.90:0.01:0.96 0.98 1.0 --width 500 --depth 400   # f1 and the shaker frequency per Omega
slosh import-matlab "064 1150 DADOS.txt"          # a configuration from a MATLAB parameter file
slosh plot configs/my_test.toml                   # redraw the figures from the .dat files, no video
slosh damping configs/my_test.toml --process-decay 1000d --save   # damping: decay + per frequency
slosh duffing configs/my_test.toml --forcing 0.64  # Duffing: epsilon of the response curve
slosh doctor                                      # is everything there? (installation, folders, every config)
slosh doctor configs/my_test.toml --no-video      # one configuration, without decoding a frame
slosh history configs/my_test.toml --freq 0960    # who processed 0960, when, with what (processing history)
slosh results configs/my_test.toml                # response curve with error bars, state of each video
slosh results configs/my_test.toml --export curve.xlsx   # the response table to .csv / .xlsx / .dat
slosh results configs/my_test.toml --plot         # the response curves in a window (zoom with its toolbar)
slosh results configs/a.toml results/b --plot cmp.png   # compare series (configs or results folders)
```

**Everything without the interface.** A whole series from a terminal:

```bash
slosh plan 0.90:0.01:0.96 0.98 1.0 --width 500 --depth 400 --prefix 064_4000
#   f1 and the frequency to set on the shaker for each Omega (--csv, --freqs-only)
slosh new D:/videos/064_4000 --width 500 --frame
#   configs/064_4000.toml: every video of the folder is a run (whole video as window),
#   depth from the name (_4000 = 400 mm, else --depth); 064_4000_frame.png has pixel
#   axes to read the ROIs on -> write [roi], [roi_dots] (or --roi / --roi-dots) and
#   the t_start / t_end of [runs]
slosh calibrate configs/064_4000.toml --frame   # the calibration frame with pixel axes
slosh calibrate configs/064_4000.toml --walls 274 1540
#   x of the two inner walls read on it (1-based): each goes to the edge within 12 px,
#   the dots are found in [roi_dots] (or --dots XL YL XR YR): no window
slosh doctor configs/064_4000.toml
slosh run configs/064_4000.toml
slosh results configs/064_4000.toml    # response curve with error bars, state of each video
slosh results configs/064_4000.toml configs/064_1150.toml --plot   # compare with another series
```

`slosh new` lists what it guessed and what is still to fill in; the calibration
log says where each wall and dot was found: check them on `calibration_check.png`.
`slosh results` prints the response curve (Ω, X̂, Ŷ, Δφ, crest, trough, wave
height, each with its error bar), where it is largest, the state of each video
(processed when, quality warnings, failed and why, not processed yet) and the
other results (damping, Duffing, figures); `--export` writes the table.
`--plot` draws the curves with their error bars in a Matplotlib window (zoom and
pan with its toolbar), or saves them with `--plot FILE.png` (`.pdf`, `.svg`).
Give several configurations or results folders to **compare series**: for each
quantity (`--quantity X_hat crest` by default; also `Y_hat phase trough H theta`)
one column per series and its difference to the first one at the same Ω, and
`--plot` puts them on the same axes; `--export` then writes every series and
difference. The frames can be watched while they are processed with
`slosh run … --show-frames`. Only replaying a video already processed, without
processing it again, needs the interface.

**Processing history.** Every video processed (or failed) — from the command
line, the interface or a parallel process — adds a line to
`processing_history.jsonl` in the results folder (`data/`), so it travels with
the data: when, who (user name of the computer) and on which computer, slosh and
Python versions, interface or command line, the video (path, size, date), the
configuration file, the settings used (ROIs, window, filter, decoder…, as in
the `.npz`), the frames, the results (X̂, Δφ, Ŷ, crests, θ̂ with errors) and
the quality warnings — or the error — and the run it belongs to (one id per
*Start* of the queue or per `slosh run`; for older lines, those less than an
hour apart), which is how Home shows the summary of the last run again. The
exact `.toml` and `calibration.json`
used are kept as copies named by their fingerprint in `data/history/`
(`config_<hash>.toml`, `calibration_<hash>.json`), so a result of an article
can be traced to the files that made it even after they change. Nothing is
deleted from it. `slosh history` prints it; on the Processing page,
*History…* (also *File → Processing history…*) shows it as a table with a
filter, *Open the configuration used* and *Copy table*.

`slosh doctor` (in the interface: *Help → Check installation…*) checks, with
✓ / ⚠ / ✗ and what to do for each item: Python and the libraries, the video
backends (FFmpeg in OpenCV, H.264 in PyAV), the workspace folders, the
temporary folder of the replay and the free disk space, and for every
configuration of the library: the file opens, the videos are found, the first
frame decodes and the ROIs fit in it, the free-decay video, the calibration
(slosh, MATLAB or none; compatible with the ROIs) and the result folders.
Missing folders are created; the rest is only reported. Exit code 1 when
something must be fixed.

### Parallel processing

Two layers, both on by default, with **the same results** as one video
after the other (checked file by file):

1. **Inside a video**, a thread decodes the next frames while the current
   one is analysed (`[reading] prefetch = 4`; 0 = off). On the IRPHE 4K
   videos: 13.8 → 19.8 frames/s.
2. **Several videos at once**, one process each (`--jobs`, `[processing]
   jobs`, *Parallel videos* on the Configuration page). `auto` looks at this computer:
   - the **physical** cores (Hyper-Threading adds little to video decoding),
     or, on a Mac with an **M chip**, the **performance** cores only (a video
     on an efficiency core would hold the queue back);
   - one video per core, but one core left to the interface (4 cores → 3
     videos);
   - the **free memory**: ~550 MB per video (measured: ~290–480 MB peak) and
     500 MB kept free;
   - inside a container, its CPU quota.

   Each process gets its share of threads (decoder, OpenCV, NumPy), so N
   videos do not each start one thread per core. Processes are started the
   same way on Windows, macOS and Linux (`spawn`), and only the parent writes
   the response files and figures. The log always says what was chosen and
   why (*Parallel: 3 videos at the same time …* or *One after the other: …
   memory: 0.9 GB free …*). `slosh bench <config>` measures 1, 2, 3…
   videos at once on *this* computer and recommends a number. Measured on a
   4-core / 8-thread Windows laptop: 1 → 17.9, 2 → 27.3, 3 → 29.9,
   4 → 30.5 frames/s (about **2×** the original speed with both layers).

`--show-frames` opens a window that follows the detection: liquid in a
translucent colour, detected profile (red), still-water line (orange), walls,
tank centre, tracked dots and the centre of mass (blue dot). Keys: **space**
pause/resume, **→** next frame while paused, **q** close the window (processing
continues). Drawing takes time; use `--display-step 3` to draw 1 out of 3
frames.

Before running you need three things, described below:

1. the **videos** of the experiment;
2. the **calibration** of the setup (`slosh calibrate`);
3. a **configuration file** (`.toml`).

---

## 1. Videos

One video per forcing frequency, with the frequency in the file name:

```
experiment/
├── 064_4000_0900.mp4
├── 064_4000_0910.mp4
└── ...
```

The frequency is written as **Ω × 1000** with 4 digits, where Ω = f / f₁ is the
dimensionless frequency (`0950` → Ω = 0.950). The natural frequency f₁ is
computed by the program from the tank width and the water depth. A trailing
`d` (e.g. `064_4000_1000d.mp4`) marks a free-decay video.

The recording setup needs:

- a fixed camera, facing the tank;
- contrast between liquid and air (coloured liquid and/or backlighting);
- two dark dots on the tank wall, visible during the whole test.

---

## 2. Calibration

The calibration tells the program where the tank walls are, where the
still-water line is, what the scale is (mm per pixel) and what the dots look
like. It is done **once per setup**:

```bash
slosh calibrate configs/my_test.toml
```

It follows the same procedure as the original MATLAB routines
(`calibrar_paredes.m` + `calibrar_por_decaimento.m`) and gives the same
numbers. There are two steps:

1. **Walls and dots.** A window shows the free-surface ROI of a frame with
   the tank at rest (by default frame 5 of the first run). Click, in this
   order:
   1. the inner edge of the **left wall**;
   2. the inner edge of the **right wall**;
   3. the centre of the **left dot**;
   4. the centre of the **right dot**.

   Right click or Backspace undoes the last point, the toolbar zooms, and
   Enter accepts. From the clicks the program gets:
   - the wall offsets: distance from the tank centre, in px;
   - the dot positions;
   - a 25×25 px template of each dot, used for tracking.
2. **Rest state.** This step is automatic. It uses the last 180 frames of the
   free-decay video (motor stopped, liquid at rest):
   - the dots are tracked with the templates, and their median gives the tank
     centre at rest;
   - the free surface is detected with **exactly** the algorithm of the
     processing, between the walls, which gives the still-water row `y_ref`;
   - the scale follows `[calibration] scale_from`: the tank width over the
     distance between the clicked walls (`"walls"`, the default),
     `dots_distance_mm` over the dot distance (`"dots"`), or `px_to_mm`
     (`"fixed"`, only when chosen); the log also prints the other values for
     comparison.

The Calibration page of the interface does the same with the clicks on the
frame (see *Calibration page* above).

The result goes to `calibration.json`, in `output_data` by default. The
program also writes `calibration_check.png`, which shows:

- the clicks and the walls;
- the median profile and `y_ref`;
- the centre at rest;
- the two templates.

**Look at it after every calibration**: a template with the dot
off-centre, for example, means a click missed the dot. `slosh run` finds the
calibration by itself. Other options:

| Command | Use |
|---|---|
| `slosh calibrate cfg.toml --frame` | only save the calibration frame with pixel axes (`<config>_calibration_frame.png`), to read the walls on it |
| `slosh calibrate cfg.toml --walls XL XR` | no window: x of the two inner walls (1-based px), each moved to the edge within 12 px; the dots are found in `[roi_dots]` (or `--dots XL YL XR YR`; `--no-snap` keeps the values given) |
| `slosh calibrate cfg.toml --picks points.json` | the 4 points from a file instead of clicking (a previous `calibration.json` also works: its clicks are reused) |
| `slosh calibrate cfg.toml --rest-only` | keep walls, dots and templates; redo only the rest state (e.g. another free-decay video) |
| `slosh calibrate cfg.toml --export-matlab FOLDER` | also write `calibracao_decaimento.mat` + `offsets_paredes.mat`, so the MATLAB code can use this calibration |
| `slosh calibrate cfg.toml --walls-from-mat` | take the walls from the MATLAB `offsets_paredes.mat` (comparison with an older MATLAB calibration) |

The `[calibration]` section of the config (section 3) sets which videos,
frames and scale are used. The calibration records the ROIs and the dot
enhancement it was made with. If the config no longer matches (dot ROI, top
of the surface ROI, `dot_enhance`), the program stops and asks for a
recalibration instead of producing wrong results.

**MATLAB calibrations are only for comparison.** slosh processes only with
its own `calibration.json` (made by `slosh calibrate` or the Calibration
page); without it, `slosh run` and the interface stop and ask for a
calibration. `[paths] decay_calibration` and `wall_offsets` may still point
to the two MATLAB files: `slosh calibrate` then prints the slosh values next
to the MATLAB ones, and `--walls-from-mat` takes the walls from
`offsets_paredes.mat` when asked for. Their fields are listed below (1-based
pixels, as in MATLAB).

**`offsets_paredes.mat`** (wall offsets)

| Field | Meaning |
|---|---|
| `offset_L_px` | distance (px) from the tank centre to the **left** inner wall (negative) |
| `offset_R_px` | distance (px) from the centre to the **right** inner wall (positive) |

**`calibracao_decaimento.mat`** (rest / free-decay calibration; 1-based pixels, as in MATLAB)

| Field | Meaning |
|---|---|
| `y_ref_local` | still-water surface row, inside the ROI |
| `ref_centro_global` | global column of the tank centre at rest |
| `px_to_mm_calib` | scale (mm/px) |
| `ref_cx_L_rest`, `ref_cy_L_rest`, `ref_cx_R_rest`, `ref_cy_R_rest` | position of the two dots at rest, inside the dot ROI |
| `template_L`, `template_R` | image patch of each dot, used for *template matching* |
| `cal_y_dot_min`, `cal_y_dot_max`, `cal_x_dot_min`, `cal_x_dot_max` | *(optional)* dot ROI used during calibration |
| `cal_usar_realce_dot` | *(optional)* whether dot enhancement was on |

When the optional fields exist, the program checks that the dot ROI and the
enhancement setting of the configuration match the calibration. If they do
not, it stops with an error instead of producing wrong results.

---

## 3. Configuration file

Every test series has one TOML file, made with your own data: the repository
ships none. Create it with the set-up guide or *New…* on the Configuration page
(a template with every key commented), or *Duplicate…* one of yours in the
configuration library. From the command line, `slosh new <folder of videos>`
writes it (see *Everything without the interface*). From a **MATLAB parameter
file** — the variables at the top of `COD_IRPHE_V12.m`, kept as
`064 1150 DADOS.txt` etc.:

```bash
slosh import-matlab "../0_64_por_cento/064 1150 DADOS.txt"     # -> configs/064_1150.toml
slosh import-matlab ../0_64_por_cento/*.txt --out configs/      # several at once
```

It maps `MODO_FILTRO`, `margem_parede_px`, `y_max_busca_roi`,
`janela_busca`, `w_tanque_mm`, `h_agua_mm`, the two ROIs, `freq`,
`t_inicio` and `t_final`, and lists what it could not fill (e.g. a missing
depth is taken from the folder name, `1150` → 115 mm). The videos are
expected in `<experiment>/<depth>/<series>_<depth>_{freq}.mp4`; when
`<depth>/dados_brutos` has the MATLAB calibration, the configuration points
to it for comparison, and the dot ROI and dot enhancement **it was made with**
win over the parameter file (they are the settings the series was actually
analysed with). Check each
imported configuration on the Configuration page (ROI view) before
processing.

Relative paths are resolved from the folder of the `.toml` itself. ROIs use
**1-based, inclusive** pixels, the same convention as image viewers and
MATLAB.

```toml
name = "my_test"

[paths]
video          = "../data/064_4000_{freq}.mp4"   # {freq} is replaced by 0900, 0910...
output_data    = "../results/my_test/data"       # also where calibration.json goes
output_figures = "../results/my_test/figures"

[tank]
width_mm       = 500     # inner width
water_depth_mm = 400     # still-water depth

[roi]          # window (px) containing the free surface
y_min = 990
y_max = 2000
x_min = 380
x_max = 1580

[roi_dots]     # band (px) containing the two dots
y_min = 1848
y_max = 1951
x_min = 380
x_max = 1580

[runs]         # one entry per video, in the same order in the three lists
freq    = ["0900", "0910", "0920"]
t_start = [  40,     40,     40  ]   # start of the steady state (s)
t_end   = [  90,     90,     90  ]   # end of the steady state (s)
```

### Options

| Section / key | Default | What it does |
|---|---|---|
| `description` | `""` | what this series is (depth, fill level, dye…): shown in the configuration library |
| `[analysis] x_hat` | `true` | horizontal CM: X̂, the phase lag relative to the tank, crests and troughs, η |
| `[analysis] y_hat` | `true` | vertical CM: Ŷ |
| `[analysis] rotation` | `false` | tank angle θ(t) from the line of the two dots, relative to rest: θ̂ and the phase lag CM × θ; the CM, the amplitudes and η are then those of the tank frame (see *Tank rotation* and *Tank frame* below). Off, the angle is only checked: a warning when the tank turns more than 0.1°. With `x_hat` and `y_hat` both off the free surface is not detected at all (only the dots are tracked: much faster) |
| `[detection] filter_mode` | `"V_drop"` | surface detection filter (see *Surface filters* below) |
| `[detection] threshold` | the filter's | minimum gradient accepted as the surface (negative for `_drop`) |
| `[detection] liquid_rgb`, `air_rgb` | — | `[R, G, B]` of the liquid and of the air, for `color_rise` |
| `[detection] search_window` | `200` | half-height (px) of the search around the previous frame's surface (the first frame of a video searches the whole ROI height) |
| `[detection] y_max_search` | `808` | row (px, inside the ROI) below which the surface is not searched; avoids the tank bottom |
| `[detection] wall_margin_px` | `2` | columns ignored next to each wall (meniscus) |
| `[detection] crest_trough_exclude_pct` | `1.0` | crest/trough of each frame: % of the columns left out at each end (percentiles 100−p and p of ζ instead of max/min, against run-up and single wrong columns; V12: 1; `0` = plain max/min) |
| `[detection] temporal_check` | `"robust"` | profile filter and 300-px jump test: `"robust"` = filters between the walls without extrapolation, a jump needs > 5 % of the columns, a kept profile cannot freeze the surface (accepted when the next frame agrees, at most 5 frames); `"v12"` = exactly MATLAB (one runaway column at a wall can freeze the surface — 0955 of 064_4000: 30 frames). `--temporal-check` on the command line |
| `[detection] y_ref_mode` | `"flat"` | still water: `"flat"` = one row `y_ref` for every column (V12); `"tilted"` = each column from its own row, on the straight line fitted to the rest profile of the calibration (corrects a still surface that is inclined in the image — 17 px across the tank on 064_4000). Needs a calibration made by slosh |
| `[detection] dot_enhance` | `false` | dot enhancement for low-contrast scenes; must match the calibration |
| `[detection] dot_enhance_method` | `"tophat"` | `"tophat"` or `"channel"` |
| `[detection.y_max_search_freq]` | — | per-frequency `y_max_search`, e.g. `"0950" = 555` |
| `[roi_x_freq]` | — | narrower horizontal ROI for some frequencies, e.g. `"0950" = [400, 1560]` |
| `[reading] mode` | `"seek"` | `"seek"` jumps straight to `t_start` (fast); `"sequential"` decodes from the beginning |
| `[reading] prefetch` | `4` | frames decoded ahead in a thread while one is analysed (0 = off; the results are the same) |
| `[processing] jobs` | `"auto"` | videos processed at the same time: `"auto"` (cores and memory of this computer) or a number (1 = one after the other) |
| `[reading] decoder` | `"opencv"` | colour conversion of the video (see *Video decoders* below); the example uses `"auto"` |
| `[paths] output_figures` | = `output_data` | figures folder |
| `[output] save_eta` | `true` | writes the full profile η(x, t) |
| `[output] error_type` | `"std"` | error bars: `"std"` (cycle-to-cycle spread) or `"sem"` (standard error of the mean) |
| `[output] amplitude_method` | `"peaks"` | how X̂, Ŷ and θ̂ are measured: `"peaks"` (mean of the semi-amplitudes, V12), `"rms"` (√2 × RMS) or `"harmonic"` (1st harmonic at the forcing frequency); see Conventions |
| `[output] save_figures` | `true` | writes the `.png` figures (turn off with `--no-figures`) |
| `[output] figure_prefix` | `""` | goes into per-video figure names, e.g. `"064"` → `cm_x_064_0960.png` |
| `[display] show_frames` | `false` | opens the frame-by-frame window (same as `--show-frames`) |
| `[display] step` | `1` | draws 1 out of N frames (same as `--display-step`) |
| `[paths] calibration` | `<output_data>/calibration.json` | calibration written by `slosh calibrate` and read by `slosh run` |
| `[paths] decay_calibration`, `wall_offsets` | — | MATLAB calibration, **comparison only** (printed by `slosh calibrate`, `--walls-from-mat`); never used to process |
| `[calibration] wall_video` | first run | frequency code (`"0900"`) or path of the video where walls and dots are clicked |
| `[calibration] wall_frame` | `5` | frame (1-based) used for the clicks; the tank must be at rest |
| `[calibration] decay_video` | the only `*_<f>d` video | free-decay video (frequency code such as `"1000d"`, or a path) |
| `[calibration] rest_start_s` | `9999` | first rest frame (s); a value beyond the end uses the last `rest_frames` frames |
| `[calibration] rest_frames` | `180` | number of rest frames |
| `[calibration] px_to_mm` | `0.431034482758620` | scale (mm/px) used only with `scale_from = "fixed"` (V12's 500 mm / 1160 px) |
| `[calibration] dots_distance_mm` | — | real distance between the dots (mm): the scale is then measured |
| `[calibration] tank_center` | `"dots"` | origin of the horizontal CM and limit between the left/right wall amplitudes: mid-point of the two `"dots"` (V12) or of the two inner `"walls"` (dot mid-point + (offset left + offset right) / 2, constant). The tank is tracked with the dots in both cases. On 064_4000 the two are 4 px (1.7 mm) apart: only the raw CM curves, the CM marker and the left/right split change, not X̂, Ŷ or the phase. Set on the Calibration page (no new calibration needed) or with `--tank-center` |
| `[calibration] scale_from` | `"walls"` | where mm/px comes from: `"walls"` (tank width ÷ distance between the inner walls, measured on this series), `"dots"` (`dots_distance_mm` ÷ dot distance), `"fixed"` (`px_to_mm`, only when chosen); `"auto"` = dots when `dots_distance_mm` is given, otherwise walls |

**Surface filters**

A filter turns the image into one channel; in each column the surface is the
strongest change of that channel going down, from the air into the liquid.
`filter_mode` is `<channel>_drop` (the liquid is lower in the channel) or
`<channel>_rise` (higher), or `M_zero_cross`.

| Channel | What it measures | Typical use |
|---|---|---|
| `V` | brightness, max(R, G, B) | `V_drop`: amber water darker than the background (V12 default) |
| `S` | saturation | `S_rise`: white light, coloured liquid |
| `RG` | R − G | `RG_rise`: magenta/purple liquid on grey |
| `M` | R + B − 2G | `M_rise`, `M_zero_cross`: magenta liquid on cream |
| `L` | luma (brightness, BT.709 weights) | `L_drop`: any liquid darker than the background |
| `R`, `G`, `B` | one colour channel | `B_drop` yellow/amber, `R_drop` blue/green, `G_drop` red/magenta |
| `Lab_L` | CIE lightness | like `L`, perceptually uniform |
| `Lab_a` | CIE a*: red (+) / green (−) | `Lab_a_rise` red or pink dye, `Lab_a_drop` green dye |
| `Lab_b` | CIE b*: yellow (+) / blue (−) | `Lab_b_rise` yellow or amber dye, `Lab_b_drop` blue dye |
| `color` | position between the air colour (0) and the liquid colour (1) | `color_rise`: any dye; needs `liquid_rgb` and `air_rgb` |

The colour filters (`Lab_*`, `color`, single channels) do not depend on the
lighting level as much as `V`, which helps when reflections or shadows make
the surface jump. For `color_rise`, run `slosh calibrate` once with any filter
that works: it prints the median colours of the liquid and of the air at rest,
to copy into `liquid_rgb` / `air_rgb`. `--filter` tries another filter
without editing the file (`slosh run cfg.toml --filter Lab_b_rise --freq 0960
--max-frames 300 --show-frames`).

**Which filter?** `slosh filters <config>` ranks every filter with every
decoder on a few pairs of consecutive frames of three videos of the series
(`--freq` / `--all-videos` for others, `--pairs`, `--filters`, `--decoders`,
`--top`, `--csv scores.csv`). No labelled frames are needed; each pair gets a
score from 0 to 1, the product of: *coverage* (columns where a surface was
found), *smoothness* (no isolated spikes), *contrast* (edge above the gradient
noise of its column), *stability* (between two consecutive frames the profile
moves like the consensus surface, so the real wave motion is not noise) and
*agreement* (difference of shape from the consensus surface — the per-column
median over the filters, one vote per filter whatever the number of decoders;
a constant offset up to 5 px is ignored, an offset beyond that counts — this
catches a filter locked on the wrong edge). It prints a table per video, an
overall ranking, where the configured pair stands, and the command to try the
best one. On clean videos many filters tie; then keep the one the calibration
was made with. A few pixels between filters are often only the side of the
same edge they mark (on 064_4000/0945 `V_drop` marks the top of the dark
meniscus line, `S_rise`/`B_drop` its middle): a constant offset that the
calibration cancels, so look at the frames before changing filter. The CSV (one row per video × decoder × filter) is
the start of an automatic choice by machine learning.

The V12 filters keep their V12 thresholds; the others use ±0.002. Change
`threshold` if the surface is lost (lower |value|) or noise is taken for the
surface (higher |value|). Calibrate again after changing the filter: `y_ref`
is measured with it (`slosh run` warns when they differ).

**Video decoders**

The camera stores YUV; turning it into RGB needs a colour matrix, and the
matrix changes the colours every filter sees.

| `decoder` | What it does |
|---|---|
| `opencv` | OpenCV: always the BT.601 matrix (the default, for older results) |
| `auto` | reads the matrix and range from the file. For the IRPHE HEVC 4K videos (tagged BT.709) it gives the same colours as MATLAB `VideoReader`: 95 % of the pixels identical, 99.7 % within one level (OpenCV: 25 % and 56 %) |
| `bt709`, `bt601` | forces a matrix, for files with missing or wrong tags |

`auto` is the right choice for new work: it is what the file asks for, and it
matches MATLAB. The PyAV decoders only convert the ROIs, so they are not
slower than OpenCV. Calibrate again after changing the decoder.

**Choosing `t_start` and `t_end`:** use only the part where the oscillation is
already steady (no start-up transient). Every mean and error bar is computed
inside this window.

---

## 4. Outputs

Everything goes to `[paths] output_data` (figures to `output_figures`). The
configs of the repository use `results/<series>/data` and
`results/<series>/figures` in this folder (see `results/README.md`; ignored by
git). `slosh run <config> --output <folder>` or *Results folder…* (Processing)
send them elsewhere. The `.dat` files are plain text
(space-separated columns) and open with `numpy.loadtxt`, Excel, MATLAB etc.

### Response curves (one row per frequency)

| File | Columns |
|---|---|
| `response_cm_x.dat` | Ω, X̂ (%), error |
| `response_cm_y.dat` | Ω, Ŷ (%), error |
| `response_surface.dat` | Ω, crest, trough, wave height, crest error, trough error (% of w) |
| `response_phase.dat` | Ω, CM–tank phase lag (°), error |
| `response_crest_trough_mm.dat` | Ω, crest (mm), trough (mm) |
| `response_wave_height.dat` | Ω, wave height (mm), wave height (% of w) |
| `response_mean_abs_cm_x.dat` / `_cm_y.dat` | Ω, mean absolute CM displacement (mm) |
| `response_angle.dat` | Ω, θ̂ of the tank (°), error — rotation analysis |
| `response_phase_angle.dat` | Ω, phase lag of the CM relative to θ (°), error — rotation and X̂ analyses |

Only the files of the analyses switched on in `[analysis]` are written (X̂:
`cm_x`, phase, crests/troughs; Ŷ: `cm_y`; rotation: the angle files).

Conventions:

- **X̂**: amplitude of the horizontal CM divided by the tank width `w`.
- **Ŷ**: amplitude of the vertical CM divided by the water depth `h`.
- **Amplitude** (X̂, Ŷ and θ̂), by `[output] amplitude_method` (*Amplitude*
  on the Configuration page). For a pure sine the three give the same value;
  they differ when the motion has harmonics or noise:
  - `peaks` (default, V12): mean of the peaks and of the trough depths
    (semi-amplitudes); every peak and trough is a sample of the error bar.
    Small secondary peaks of a harmonic count as peaks and pull it down.
  - `rms`: √2 × RMS of the signal around its mean, the amplitude of a sine
    with the same energy (harmonics count); error bar from the value of each
    forcing period.
  - `harmonic`: amplitude of the component at the forcing frequency
    (least-squares A cos ωt + B sin ωt with a straight line, the fit of the
    phase lag); harmonics and noise are left out; error bar from the same
    fit on segments of two periods.
  Changing it makes the processed videos out of date. Results processed
  before this setting existed were made with `peaks`.
  `slosh.analysis.error_bars.offline_error_bars(..., method=...)` compares
  the methods on saved series without the videos.
- **Crest / trough**: mean of the peak of every forcing cycle, divided by `w`.
- **Phase lag**: ≈ 0° well below resonance, −90° at resonance and ≈ −180° well
  above.
- **Error**: according to `error_type`. `std` is the cycle-to-cycle spread;
  `sem` is the uncertainty of the mean (`std / √N`, N = number of cycles).

### Time series (one file per frequency `<f>`)

| File | Columns |
|---|---|
| `cm_x_<f>.dat` | time (s), horizontal CM (mm) |
| `cm_y_<f>.dat` | time (s), vertical CM (mm) |
| `tank_<f>.dat` | tank position (mm) |
| `amp_left_right_<f>.dat` | time (s), elevation of largest magnitude in the left and right halves of the tank (mm, signed) |
| `crests_troughs_<f>.dat` | time (s), crest (% of w), trough (% of w) |
| `eta_profile_<f>.dat` | full profile η(x, t), see below |
| `angle_<f>.dat` | time (s), tank angle θ (°, relative to rest, counter-clockwise in the image positive) — rotation analysis |
| `result_<f>.npz` | every series and result above, in a single file |

Outside the `[t_start, t_end]` window the series are `NaN`.

**Tank rotation** (`[analysis] rotation = true`). The two dots define a line
fixed to the tank; its angle at rest comes from the calibration, and in every
frame θ = angle now − angle at rest (so the dots need not be at the same
height, and a camera that is not level does not matter: on 064_4000 the line
of the dots is already 0.29° off at rest). With the dots 695 px apart, 0.1 px
on a dot is about 0.01°. A frame where a dot was rebuilt from the other one, or
touched the top or bottom of `[roi_dots]`, has no angle (NaN): **make the dot
ROI tall enough for the dots to go up and down** (the log warns when they
touch it). With the rotation analysis on, a hidden dot is rebuilt along the
line turned by the last angle.

**Tank frame** (rotation analysis on). The mid-point of the dots and the angle
of their line give the rigid motion of the tank in every frame — rotation about
the hexapod pivot, translation, or both; the pivot need not be known. The
surface is still detected in the columns of the image, then every point is
carried back to where it is on the tank at rest (the calibration): the walls,
the centre line, the still-water line and the η grid stay where they were
calibrated, and the CM, the wall amplitudes, the crests and troughs and η are
those of the tank frame. A static tilt is then a CM displacement (the water
stays horizontal, the tank does not): a tank turned by θ with still water has
X_CM = −tan θ · ⟨ξ²⟩ / H. On a synthetic tank turning ±4° about a pivot 300 px
below the dots the CM is within 0.02 mm of that, frame by frame; the same video
without the tank frame is 3.7 mm off (more than half the signal). With the
tank only translating, both give the same X̂. The tracker then checks that the
dots keep their distance of rest (±4 px) instead of the ±20 px from rest of V12,
which a far pivot exceeds. The tank position (phase lag CM × tank) is still the
horizontal motion of the mid-point of the dots. The animation draws the walls
and the centre line leaning with the tank, and the *Angle θ* panel of the
Processing page follows θ live (see *Processing page* above).

**Profile η(x, t)** — recorded in the tank frame of reference, as if the tank
were still:

- every **row** is a position x, from 0 (left wall) to the tank width (right
  wall), with about one point per pixel;
- every **column** is a frame of the steady-state window;
- the value is the total water height above the bottom (mm);
- `NaN` where nothing was detected (meniscus next to the walls).

### Figures

Written to `[paths] output_figures` at the end of each video. The response
curves are redrawn after every frequency, so they can be watched growing
during the series.

| File | Content |
|---|---|
| `amp_left_right_<p>_<f>.png` | elevation in the left and right halves × time |
| `crests_troughs_<p>_<f>.png` | crests and troughs (% of w) × time |
| `cm_x_<p>_<f>.png` | horizontal CM × time |
| `cm_y_<p>_<f>.png` | vertical CM × time |
| `tank_<p>_<f>.png` | tank position × time |
| `hysteresis_<p>_<f>.png` | CM × tank position loop |
| `response_surface.png` | crests and troughs × Ω, with error bars |
| `response_phase.png` | phase lag × Ω, with error bars |
| `response_cm_x.png` | X̂ × Ω, with error bars |
| `response_cm_y.png` | Ŷ × Ω, with error bars |

`<p>` is `figure_prefix` (left out when empty) and `<f>` the frequency.

`slosh plot` redraws every figure from the saved `.dat` files, without
processing video. `--data FOLDER` reads another results folder (including
legacy MATLAB folders, with or without error columns); `--out FOLDER` changes
the destination; `--freq` limits the per-video figures; `--response-only`
draws only the four response curves.

The functions can also be used directly from Python, with any arrays:

```python
from slosh import plots
plots.plot_cm_x_response(omega, x_hat, f1_hz, "figures/", err=err_x_hat)
```

### Reading the results

```python
import numpy as np

r = np.load("results/result_0960.npz")
print(r["phase_deg"], "±", r["err_phase_deg"])

eta = r["eta"]        # [position x, frame], mm
x   = r["xi_mm"]      # x axis (mm), 0 = left wall
t   = r["time"]       # s
```

---

## 5. Compatibility with older results and configs

Earlier versions of this project (and the original MATLAB code) used
Portuguese names. They are still understood:

- **Result folders** written by MATLAB (`dados_*.dat`, `resultado_*.npz`) are
  read by `slosh plot`, by the analysis tools and by the interface. New runs
  write the English names listed above, e.g. `dados_fase.dat` →
  `response_phase.dat`, `dados_movimento_cm_<f>.dat` → `cm_x_<f>.dat`. The
  full mapping is in `src/slosh/filenames.py`.
- **Config files** with the old keys (`[caminhos]`, `saida_dados`, `[ensaios]`,
  `t_inicio`, …) still load; `slosh run` prints which keys to rename. The full
  mapping is in `src/slosh/config.py` (`LEGACY_SECTIONS`, `LEGACY_KEYS`).
- **Interface preferences** (recent folders, theme) saved by earlier versions
  are kept.

---

## 6. Troubleshooting

| Symptom | Probable cause / solution |
|---|---|
| Something does not work and the cause is unclear | run `slosh doctor` (or *Help → Check installation…*): it lists what is missing |
| `Calibration INCOMPATIBLE with the dot ROI` | `[roi_dots]` differs from the one used during calibration: fix the ROI or recalibrate |
| `Dot enhancement INCOMPATIBLE` | `dot_enhance` differs from the calibration |
| `Calibration INCOMPATIBLE with the surface ROI` | `[roi] y_min` changed after the calibration (`y_ref` is a row of the ROI): recalibrate |
| `No calibration found` | run `slosh calibrate <config>` or use the Calibration page (MATLAB `.mat` files are only for comparison) |
| `Set [calibration] decay_video` | none or several `*_<f>d` videos next to the runs: say which one is the free decay |
| `The free surface was not found on the rest frames` | check `[roi]`, `filter_mode` and `y_max_search` on the free-decay video |
| `runs.freq, runs.t_start and runs.t_end must have the same length` | the three lists of `[runs]` have different lengths |
| `TOMLDecodeError: Invalid statement (at line 1, column 1)` | the `.toml` was saved as UTF-8 **with BOM** (common with PowerShell 5.1). Save it as UTF-8 without BOM |
| The surface "dives" to the tank bottom | lower `y_max_search` or set `y_max_search_freq` for that frequency |
| Wrong surface next to the walls | increase `wall_margin_px` |
| The video does not open | check the `video` pattern and the codec; OpenCV (or PyAV, for `decoder` other than `opencv`) must be able to decode the file |
| The surface is lost or jumps | try another `filter_mode` (`--filter … --show-frames`), adjust `threshold`, or use `decoder = "auto"` |
| `calibration made with decoder = …` | the calibration was made with another decoder or filter: run `slosh calibrate` again |
| Slow processing | test first with `--max-frames 300` and one frequency (`--freq`); run `slosh bench` and use the recommended `--jobs` |
| The computer becomes slow / runs out of memory while processing | fewer parallel videos (`--jobs 1` or 2, *Parallel videos* on the Configuration page) |

---

## Code layout

```
START_GUI.bat       interface launcher for Windows (double-click)
start_gui.sh        interface launcher for Linux / macOS
src/slosh/
  cli.py            the `slosh` command
  config.py         reading of the .toml file (+ legacy keys)
  calibration.py    calibration files (slosh JSON, MATLAB .mat), loading and checks
  calibrate.py      the calibration itself: walls/dots from 4 points, rest state
                    (no window: the points come in as data)
  calibration_plot.py   check image of a calibration
  calibration_picker.py temporary click window of `slosh calibrate`
  video.py          video reading and decoders (OpenCV, or PyAV + own YUV -> RGB)
  dots.py           tank tracking with the dots (template matching, blob detection)
  surface.py        surface filters, detection and filtering of the profile
  filter_rank.py    slosh filters: ranking of the filters and decoders on a video
  physics.py        natural frequency, CM, amplitudes and phase lag
  stats.py          error bars and per-cycle peaks
  quality.py        quality flags of every frame (dot rebuilt, no dot, surface lost/kept) and warnings
  calcheck.py       is the calibration in use right for this setup? (files and a frame: ok / suspect)
  provenance.py     the settings each video was processed with; which results are out of date
  errors.py         what an error of the processing means and what can fix it
  runlog.py         the processing history: who, when, with which configuration and slosh
  pipeline.py       processing of each video and writing of the outputs
  parallel.py       several videos at once (processes, thread budget, slosh bench)
  library.py        configuration library: list, summary, duplicate
  manual.py         where the compiled manual (PDF) is (gui/manual.py opens it: Home, F1)
  matlab_params.py  MATLAB parameter files (BLOCK 0 of V12) -> configuration
  resources.py      cores (physical, Apple performance cores) and memory of this computer
  filenames.py      output file names (+ legacy MATLAB names)
  viewer.py         frame-by-frame display window
  plots.py          per-video figures and response curves
  gui/              graphical interface (PySide6); replay.py: temporary frame cache of the animation
    home.py           Home page (lab_data.py + lab_panel.py: the start page, every series;
                      series_data.py + series_panel.py: the Overview of a series;
                      thumbs.py: the pictures of the Videos tab;
                      series_export.py: Export the figures of a series;
                      scan.py: Qt-free folder logic; progress.py: the steps of the
                      experiment read from disk; reveal.py: show a file in the file manager;
                      naming.py + rename_dialog.py: videos outside <prefix>_<freq>.mp4;
                      recent.py: the summary under each recent folder)
    configuration.py  Configuration page; config_doc.py: Qt-free editing of the .toml (tomlkit);
                      history.py: undo / redo of the forms; new_series.py: a new series
                      from one already set up;
                      info.py + help_texts.py: the ⓘ buttons and their explanations
    calibration_page.py  Calibration page (zoomable frame, points, scale, run in a thread, save)
    commands.py       command palette (Ctrl+K); shortcuts.py: the list of keyboard shortcuts (Ctrl+/)
    error_panel.py    failures explained, with the buttons that fix them; history_dialog.py: the
                      processing history as a table
    processing.py     Processing page; worker.py runs the pipeline in a thread,
                      jobs.py is the (Qt-free) queue and its time left, live.py the animation/traces,
                      summary.py the summary at the end of the queue, notify.py the notification
                      and the taskbar progress
    results.py        Results page (Matplotlib inside Qt, hover read-out);
                      results_data.py: Qt-free loading, overlay curves and peaks;
                      results_eta.py: η(x, t) of a video; results_compare.py: differences
                      to a reference set; figure_export.py: size/font/format of a saved figure;
                      tables.py: .dat/.csv/.xlsx tables read and written (no Qt);
                      table_dialog.py: the columns of a table and the plot it goes on
  matlab_compat.py  exact numerical equivalents of MATLAB functions
  analysis/         analyses on the .dat files, without video
tests/              tests with synthetic images
configs/            configuration library (only the example is in git)
results/            outputs of slosh, one folder per series (data/, figures/); ignored by git
```

The whole package uses **0-based** indices. The conversion from the 1-based
convention of the ROIs and of the calibration only happens in `config.py` and
`calibration.py`.

---

## Roadmap

- Filter and decoder chosen automatically (machine learning) from labelled frames.
- Export of a replay recording as a video file (the frames are in the temporary cache).
- Sub-pixel precision and temporal smoothing in the surface detection.
- Duffing model fit to the response curves.
- Short example video and continuous integration running the tests.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0-or-later).

Anyone may use, study, modify and share this code, including for commercial
work. Any modified version that is distributed, or offered to others over a
network (a web service, for example), must be released under the same license,
with its full source code. Closed derivatives are not allowed.

## Reference

Bäuerlein, B. & Avila, K. (2021). *Phase lag predicts nonlinear response maxima
in liquid-sloshing experiments.* Journal of Fluid Mechanics, 925, A22.
https://doi.org/10.1017/jfm.2021.576
