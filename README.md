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
   | **Linux / macOS** | in a terminal, inside the project folder: `bash start_gui.sh` |

The **first time**, the launcher prepares everything by itself: it creates the
Python environment (`.venv` folder) and installs the program and the
interface. This takes a few minutes and needs internet. **Afterwards the
window opens right away**, in about one second and without a console window.

Tip: drop an experiment folder **onto `START_GUI.bat`** and the interface
opens directly in it.

**What the interface does today:**

- **Home** opens an experiment folder and shows what is inside — the
  frequency videos (with Ω), the free-decay video, the calibration and the
  results — with a type filter, search and a preview (first frame and
  metadata of a video, calibration values, content of the `.dat` files,
  figures).
- **Processing** runs one or more videos with live feedback (details below).

The Configuration, Calibration and Results steps are being developed; until
then the `.toml` file is edited in a text editor (section 3) and the
calibration comes from MATLAB (section 2).

### Processing page

1. **Configuration** (top): pick the `.toml` of the series. The list offers
   the configs of the open folder, the recently used ones and those in
   `configs/`; the one whose videos are in the folder opened on Home is
   selected automatically. The chips below say whether every video was found,
   whether the calibration is usable and where the results go (click
   *Output* to open that folder). *Open in editor* + the reload button let you
   edit the file and read it again.
2. **Queue** (left): every run of the config, with Ω and its state. Tick the
   videos to process (*All*, *None* or *Not yet processed* help). States:
   *Waiting #n*, *Running x %*, *Done*, *Failed*, *Stopped — will resume*,
   *Video not found*. Videos can be ticked or unticked while the queue runs.
   A finished video leaves the queue (tick it again to redo it). The log
   below shows the same messages as `slosh run`.
3. **Live view** (right):
   - the frame animation (same drawing as MATLAB's `MOSTRAR_FRAMES`);
   - the live traces of the centre of mass;
   - the current file, the frame and how many are left, the speed, the
     estimated time, the position in the queue, the last result and two
     progress bars.
4. **Bar** (bottom):
   - *CM X motion*, *CM Y motion* and *Frame animation* choose what the live
     view shows, and can be changed while processing. They do not change the
     results: both CM components are always computed and saved.
   - *Frames per video* limits a quick test (0, shown as "whole window" =
     the whole time window of the config).
   - *Start*, *Pause*/*Resume*, *Next frame* (while paused) and *Stop*.

The files written are the same as with `slosh run`. There is one
difference when only some frequencies are processed: the rows of the
response curves (`response_*.dat`) are **merged**. The rows of the processed
frequencies are replaced, the rows of the others are kept, and the
response figures are redrawn from the merged files. *Stop* interrupts the
current video without saving it; videos already finished keep their results.
Closing the window while processing asks for confirmation first.

The default theme is dark; **View → Theme** switches to light or to following
the system theme (the choice is remembered).

**If something goes wrong:**

| Situation | Solution |
|---|---|
| "Python 3.10 or newer was not found" | install Python (link above) ticking *Add python.exe to PATH* |
| Error during the first installation | check the internet connection, delete the `.venv` folder and run the launcher again |
| You want to force a reinstall | delete the `.venv` folder and run the launcher |
| Unexpected error while the interface is open | it is shown in a dialog with the details; the program stays open |

---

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

This installs the dependencies (NumPy, SciPy, OpenCV, Matplotlib) and the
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
slosh run configs/my_test.toml --freq 0960 0970   # only some
slosh run configs/my_test.toml --max-frames 300   # quick test
slosh run configs/my_test.toml --show-frames      # window with the frame-by-frame detection
slosh plot configs/my_test.toml                   # redraw the figures from the .dat files, no video
```

`--show-frames` opens a window that follows the detection: liquid in a
translucent colour, detected profile (red), still-water line (orange), walls,
tank centre, tracked dots and the centre of mass (blue dot). Keys: **space**
pause/resume, **→** next frame while paused, **q** close the window (processing
continues). Drawing takes time; use `--display-step 3` to draw 1 out of 3
frames.

Before running you need three things, described below:

1. the **videos** of the experiment;
2. the **calibration files** of the setup;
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
like. It is done **once per setup** and read from two files:

> **Current limitation:** the calibration is still produced by the project's
> original MATLAB routines (`calibrar_paredes.m` and
> `calibrar_por_decaimento.m`). Porting them to Python is on the roadmap. In
> the meantime, any tool that writes the fields below into a `.mat` file
> works, for example `scipy.io.savemat`. File and field names are the ones
> used by the MATLAB code.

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

Every test series has one TOML file. Copy the example and edit it:

```bash
cp configs/example_064_4000.toml configs/my_test.toml
```

Relative paths are resolved from the folder of the `.toml` itself. ROIs use
**1-based, inclusive** pixels, the same convention as image viewers and
MATLAB.

```toml
name = "my_test"

[paths]
video             = "../data/064_4000_{freq}.mp4"   # {freq} is replaced by 0900, 0910...
output_data       = "../data/results"
decay_calibration = "../data/calibracao_decaimento.mat"
wall_offsets      = "../data/offsets_paredes.mat"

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
| `[detection] filter_mode` | `"V_drop"` | surface detection criterion (table below) |
| `[detection] search_window` | `200` | half-height (px) of the search around the previous frame's surface |
| `[detection] y_max_search` | `808` | row (px, inside the ROI) below which the surface is not searched; avoids the tank bottom |
| `[detection] wall_margin_px` | `2` | columns ignored next to each wall (meniscus) |
| `[detection] dot_enhance` | `false` | dot enhancement for low-contrast scenes; must match the calibration |
| `[detection] dot_enhance_method` | `"tophat"` | `"tophat"` or `"channel"` |
| `[detection.y_max_search_freq]` | — | per-frequency `y_max_search`, e.g. `"0950" = 555` |
| `[roi_x_freq]` | — | narrower horizontal ROI for some frequencies, e.g. `"0950" = [400, 1560]` |
| `[reading] mode` | `"seek"` | `"seek"` jumps straight to `t_start` (fast); `"sequential"` decodes from the beginning |
| `[paths] output_figures` | = `output_data` | figures folder |
| `[output] save_eta` | `true` | writes the full profile η(x, t) |
| `[output] error_type` | `"std"` | error bars: `"std"` (cycle-to-cycle spread) or `"sem"` (standard error of the mean) |
| `[output] save_figures` | `true` | writes the `.png` figures (turn off with `--no-figures`) |
| `[output] figure_prefix` | `""` | goes into per-video figure names, e.g. `"064"` → `cm_x_064_0960.png` |
| `[display] show_frames` | `false` | opens the frame-by-frame window (same as `--show-frames`) |
| `[display] step` | `1` | draws 1 out of N frames (same as `--display-step`) |

**Surface detection modes**

| `filter_mode` | When to use |
|---|---|
| `V_drop` | liquid darker than the air (e.g. amber lighting) |
| `S_rise` | white lighting and a saturated (coloured) liquid |
| `RG_rise` | magenta/purple liquid on a grey background |
| `M_rise` | magenta liquid on a cream background |
| `M_zero_cross` | like `M_rise`, more robust with strong sloshing and *run-up* at the walls |

**Choosing `t_start` and `t_end`:** use only the part where the oscillation is
already steady (no start-up transient). Every mean and error bar is computed
inside this window.

---

## 4. Outputs

Everything goes to `[paths] output_data`. The `.dat` files are plain text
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

Conventions:

- **X̂**: semi-amplitude of the horizontal CM divided by the tank width `w`.
- **Ŷ**: semi-amplitude of the vertical CM divided by the water depth `h`.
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
| `result_<f>.npz` | every series and result above, in a single file |

Outside the `[t_start, t_end]` window the series are `NaN`.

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
| `Calibration INCOMPATIBLE with the dot ROI` | `[roi_dots]` differs from the one used during calibration: fix the ROI or recalibrate |
| `Dot enhancement INCOMPATIBLE` | `dot_enhance` differs from the calibration |
| `runs.freq, runs.t_start and runs.t_end must have the same length` | the three lists of `[runs]` have different lengths |
| `TOMLDecodeError: Invalid statement (at line 1, column 1)` | the `.toml` was saved as UTF-8 **with BOM** (common with PowerShell 5.1). Save it as UTF-8 without BOM |
| The surface "dives" to the tank bottom | lower `y_max_search` or set `y_max_search_freq` for that frequency |
| Wrong surface next to the walls | increase `wall_margin_px` |
| The video does not open | check the `video` pattern and the codec; OpenCV must be able to decode the file |
| Slow processing | test first with `--max-frames 300` and one frequency (`--freq`) |

---

## Code layout

```
START_GUI.bat       interface launcher for Windows (double-click)
start_gui.sh        interface launcher for Linux / macOS
src/slosh/
  cli.py            the `slosh` command
  config.py         reading of the .toml file (+ legacy keys)
  calibration.py    reading and checking of the calibration
  video.py          video reading
  dots.py           tank tracking with the dots (template matching)
  surface.py        detection and filtering of the free-surface profile
  physics.py        natural frequency, CM, amplitudes and phase lag
  stats.py          error bars and per-cycle peaks
  pipeline.py       processing of each video and writing of the outputs
  filenames.py      output file names (+ legacy MATLAB names)
  viewer.py         frame-by-frame display window
  plots.py          per-video figures and response curves
  gui/              graphical interface (PySide6)
    home.py           Home page (scan.py: Qt-free folder logic)
    processing.py     Processing page; worker.py runs the pipeline in a thread,
                      jobs.py is the (Qt-free) queue, live.py the animation/traces
  matlab_compat.py  exact numerical equivalents of MATLAB functions
  analysis/         analyses on the .dat files, without video
tests/              tests with synthetic images
configs/            configuration examples
```

The whole package uses **0-based** indices. The conversion from the 1-based
convention of the ROIs and of the calibration only happens in `config.py` and
`calibration.py`.

---

## Roadmap

- Interactive calibration in Python (no more MATLAB dependency).
- Processing several frequencies in parallel.
- Sub-pixel precision and temporal smoothing in the surface detection.
- Duffing model fit to the response curves.
- Short example video and continuous integration running the tests.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE).

## Reference

Bäuerlein, B. & Avila, K. (2021). *Phase lag predicts nonlinear response maxima
in liquid-sloshing experiments.* Journal of Fluid Mechanics, 925, A22.
https://doi.org/10.1017/jfm.2021.576
