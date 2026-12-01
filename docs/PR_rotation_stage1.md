## Summary

Stage 1 of the tank rotation analysis. The hexapod will run experiments in which the tank rotates about a pivot, alone or combined with a horizontal motion. To analyse them, the processing must read how the tank angle changes over time.

This PR adds two things:

1. **A choice of analyses** at the top of the configuration: X̂ (horizontal CM), Ŷ (vertical CM) and rotation. A run computes only what was asked; for example, rotation stays off for horizontal-only experiments.
2. **The tank angle θ(t)**, measured from the two tracking dots that already follow the tank. It gives the angle amplitude θ̂ per frequency and the phase lag of the CM relative to θ.

With the defaults (X̂ and Ŷ on, rotation off), every existing configuration gives the same results as before.

The rotation work is planned in three stages:

| Stage | Content | Status |
|---|---|---|
| 1 | Choice of analyses; θ(t), θ̂ and phase CM × θ from the dots | **this PR** |
| 2 | X̂ / Ŷ in the tank reference frame: centre line, walls, η and CM turned with the tank (needed later for the coupling matrix) | next |
| 3 | Animation (tilted walls and centre, line of the dots, angle readout) and live angle trace in Processing | after stage 2 |

---

## 1. Choice of analyses

### Configuration file

A new `[analysis]` section, written right after `name` / `description` in new configurations:

```toml
[analysis]            # what the processing computes (the surface is only detected for X̂ / Ŷ)
x_hat = true          # horizontal CM: X̂, phase lag, crests and troughs, η
y_hat = true          # vertical CM: Ŷ
rotation = false      # tank angle θ(t) from the line of the two dots: θ̂, phase lag CM × θ
```

- The section is optional: older configurations without it keep X̂ and Ŷ on and rotation off.
- Values must be booleans. Unknown keys are errors, and at least one analysis must be on.

### Configuration page

- **Analyses** row in the "Videos and results" group, just below Name and Description, with three boxes: *X̂ horizontal CM*, *Ŷ vertical CM*, *Rotation θ of the tank*.
- The last ticked box cannot be unticked.
- A note under the boxes says what the choice implies, e.g. that only the dots are tracked when X̂ and Ŷ are both off.

### What each analysis computes and writes

| Analysis | Computed | Files |
|---|---|---|
| always | dot tracking, tank position, tank angle check | `tank_<f>.dat`, `.npz` |
| X̂ **or** Ŷ | free-surface detection, η, crests / troughs, amplitudes left / right | `amp_left_right_<f>.dat`, `crests_troughs_<f>.dat`, `eta_profile_<f>.dat` |
| X̂ | horizontal CM, X̂, phase lag CM × tank, V12 figures | `cm_x_<f>.dat`, `response_cm_x.dat`, `response_phase.dat` |
| Ŷ | vertical CM, Ŷ | `cm_y_<f>.dat`, `response_cm_y.dat` |
| rotation | θ(t), θ̂, phase lag CM × θ (needs X̂) | `angle_<f>.dat`, `response_angle.dat`, `response_phase_angle.dat` |

- With **X̂ and Ŷ both off**, PARTs 2–4 (surface detection) are skipped entirely and only the dots are tracked, so rotation-only runs are much faster.
- The response tables (`_summary_tables`) only contain the columns of the analyses that ran.
- **"Processed"** now means that any of `cm_x`, `cm_y` or `angle` exists for that frequency. This affects Home (tick and colour), the progress strip, Processing and the process dialog, through the new `find_processed()` / `processed_freqs()` in `filenames.py`. Before, only `cm_x` counted, so a Ŷ-only or rotation-only run would have looked unprocessed.
- The **free-decay video** of the Damping page always computes X̂, whatever the configuration says, because the damping fit needs it.

---

## 2. Tank angle θ(t)

### How it is measured

- The calibration already stores the vector between the two dots at rest, `(dist_x, dist_y)`. Its angle is the rest angle `φ₀ = atan2(dist_y, dist_x)`; for the 4000 calibration, φ₀ ≈ 0.29°.
- In each frame where both dots are found, the tracker measures the angle φ of the current dot-to-dot vector. The tank angle is θ = −(φ − φ₀), in degrees.
  - **Sign:** positive means counter-clockwise in the image. The minus sign is there because the image y axis points down.
- The line through the dots is parallel to the still free surface. θ is therefore the angle between that line at rest and the same line now, which is the "invisible line" of the idea.
- **Frames without an angle (NaN):** when a dot is missing or reconstructed, or touches the edge of its ROI (see below).
- **θ̂:** the semi-amplitude of θ minus its mean over the analysis window, with the same samples and error bar as X̂.
- **Phase lag CM × θ:** uses the same `phase_fit` and segment deviations as the phase lag CM × tank, with θ as the reference signal.

### Rotation on

- Writes `angle_<f>.dat` (t, θ), plus θ̂ in `response_angle.dat` and the phase lag in `response_phase_angle.dat`. Both response files use the same layout as the other response files, with the error columns last.
- **A hidden dot is rebuilt along the turned line.** When a wave covers one dot, it is reconstructed from the other one using `(dist_x, dist_y)` turned by the last measured angle, instead of the rest vector. With rotation off, the reconstruction is unchanged, so existing results stay identical.
- Log line: `Tank angle θ: θ̂ = … ± … | mean … from the calibration`, plus the share of frames without both dots.

### Rotation off

The angle is still measured, because it costs almost nothing. It is only reported, never used:

```
Tank angle (rotation analysis off, not used): mean +0.068° from the calibration, ±0.012° (1–99 %)
```

The log warns in two cases:
- **The tank swung more than ±0.1°:** X̂ and Ŷ assume a tank that only translates, so switch the rotation on or check the shaker.
- **The mean tilt is more than 0.1° away from the calibration:** the tank or the camera probably moved, so recalibrate.

The threshold `TILT_WARN_DEG = 0.1` comes from the real videos (section 4). It sits about an order of magnitude above the noise of a tank that does not rotate.

### Edge guard of the dot ROI

The tests found a silent failure mode:
- When the tank turns, one dot goes up and the other down.
- If the dot ROI is not tall enough, the template search pins the dot to the ROI border.
- The angle then **saturates without any error**: on the synthetic tank, 1.43° was measured for a real 2°.

Fix:
- A dot whose position is within half a template (+0.5 px) of the top or bottom of the ROI is flagged as "at the edge".
- Those frames get no angle. They are counted in the tracker stats (`edge`), and the log says:
  `WARNING: a dot touched the top or bottom of the dot ROI in N frames … make [roi_dots] taller`.
- The ROI is sized by the user for now. As a rule, each side needs a vertical margin of at least `(distance between the dots / 2) · sin(θ_max)` plus about 13 px (half the template).

### Results page

| View | Content |
|---|---|
| Series → *Tank angle θ (from the line of the dots)* | `angle_<f>.dat` against time, with a zero line |
| Response → *Rotation amplitude of the tank θ̂* | `response_angle.dat` against Ω |
| Response → *Phase lag of the CM relative to the tank angle θ* | `response_phase_angle.dat` against Ω, with the phase reference lines |

---

## 3. Files changed

**Core**
- **`config.py`**
  - Adds `ANALYSES`, the fields `analysis_x_hat` / `analysis_y_hat` / `analysis_rotation`, and the `analyses` and `detect_surface` properties.
  - Parses and validates `[analysis]`.
- **`dots.py`** (`DotTracker`)
  - New attributes: `rotation`, `rest_phi`, `phi`, `measured` and `n_edge`.
  - Adds the `_at_edge` check and the `angle_deg` property.
  - Rebuilds a hidden dot along the turned line when `rotation` is on; `stats()` now includes `edge`.
- **`pipeline.py`**
  - Records the angle per frame and gates surface detection, X̂, Ŷ and the phase lag behind their analyses.
  - Adds `_tank_angle()`, `_phase_vs_angle()` and `_log_timings()`.
  - Each analysis writes only its own files and only its own response columns, and the `.npz` carries the angle fields.
  - `_mean()` is `np.nanmean` without the RuntimeWarning on all-NaN series (bit-identical results).
- **`filenames.py`**: adds the `angle` series and the `angle` / `phase_angle` response names, `PROCESSED_KINDS`, `find_processed()` and `processed_freqs()`.
- **`damping.py`**: the free-decay run forces X̂ on.

**GUI**
- **`config_doc.py`**: field docs and the `[analysis]` block of the template.
- **`configuration.py`**: the Analyses row (boxes and note); `_analysis_toggled` keeps one box ticked; values are read and written in `_fill`.
- **`results_data.py`, `results.py`**: the three new views and their reference lines.
- **`home.py`, `progress.py`, `processing.py`, `process_dialog.py`**: "processed" goes through `find_processed` / `processed_freqs`.

**Docs**
- **README**: `[analysis]` in the options table, new rows in the series and response tables, and a "Tank rotation" paragraph.
- **Manual**: `[analysis]` in the options table, the new files, a "Tank angle" paragraph in PART 1 (`sec:rotation`), and a sentence in the Configuration section.

**Tests**
- **`tests/test_rotation.py`** (new, 11 tests). It uses a synthetic tank with sub-pixel dots turning ±2° about their mid-point and a tall dot ROI, and covers:
  - the analysis switches in the configuration (defaults, validation, errors);
  - the file names and the "processed" helpers;
  - the angle and its sign;
  - a hidden dot rebuilt along the turned line;
  - a dot at the ROI edge giving no angle;
  - the files written by rotation on, rotation only (no surface) and Ŷ only (no X̂);
  - rotation off only checking the angle;
  - the Analyses row of the configuration page.
- **`tests/test_dots_tracker.py`**: the stats dict now includes `edge: 0`.

---

## 4. Accuracy

**Synthetic tank turning ±2° (known angle):**
- RMS error 0.011°, maximum 0.025°.
- θ̂ = 2.018° for 2°.

**Real 4000 videos with rotation on.** There was no rotation in these runs, so this measures the noise floor. The runs used 600 frames each, the data was read-only and the output went to a temporary folder.

| Video | θ̂ | mean from calibration | std of θ |
|---|---|---|---|
| 0960 | 0.023° ± 0.003° | +0.068° | 0.0081° |
| 1000 | 0.020° | +0.050° | 0.0065° |

- A tank that does not rotate reads about 0.007° of noise.
- The mean offset of +0.05° to +0.07° is a small tilt relative to the calibration frame, below the 0.1° warning.
- The phase lag CM × θ is meaningless in these runs, because θ is pure noise.

---

## 5. Limitations and next steps

- **X̂ and Ŷ are still computed for a tank that only translates.** With rotation on, the centre line, walls, η and CM are not yet turned with the tank. That is stage 2, which works in the tank reference frame (needed for the coupling matrix) and handles combined translation + rotation about the hexapod pivot. The README and the manual say this explicitly.
- **No animation or live trace of the angle yet** (stage 3).
- **The V12 figures need X̂**, so they are skipped when X̂ is off.
- **The dot ROI and the maximum angle are sized by the user.** The edge guard catches an ROI that is too short, but it does not resize it.
- **No real video with rotation has been processed yet.**

---

## Test plan

- [x] Full suite: **431 passed** (11 new in `tests/test_rotation.py`).
- [x] Defaults unchanged: existing configurations write the same files with the same values (the existing pipeline and results tests pass unchanged; only the tracker stats gained the `edge` key).
- [x] Rotation on, real 4000 videos 0960 and 1000: θ̂ ≈ 0.02°, consistent with a tank that does not rotate; noise about 0.007°.
- [x] Configuration page: the Analyses row reads and writes `[analysis]`, and the last box cannot be unticked.
- [ ] First hexapod run with rotation: compare θ̂ with the commanded amplitude and check the sign convention against the hexapod's.
- [ ] Check that no `[roi_dots]` edge warning appears at the largest angle planned.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
