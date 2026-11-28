# MATLAB → Python parity

Survey of 2026-11-14 comparing `códigos/COD_IRPHE_V12.m` (version of
2026-11-06) and the 40 `.m` functions/scripts of the `códigos/` folder with
`slosh` (commit `d52e229`), updated afterwards (see the dated updates at the
end). Since 2026-11-20 the Python code is in English; MATLAB names (which stay
in Portuguese) are quoted as they are.

**Summary:** the core of V12 is ported: tracking, surface, CM, phase, the
`.dat` files, the frame-by-frame display and the figures. The November changes
(per-cycle crests/troughs and error bars) were ported and validated on
2026-11-14. Outside V12, the calibrations and almost all of the analysis
(damping, Duffing, theoretical phase) are not ported yet.

Legend: ✅ ported · ⚠️ ported but outdated or different · ❌ missing · 🗑️ do not port (legacy)

---

## 1. `COD_IRPHE_V12.m`, block by block

| V12 block | What it does | Python | Status |
|---|---|---|---|
| BLOCKS 0–2 | parameters, ROIs, paths, time windows | `config.py` + TOML | ✅ (only the TOML of depth 4000 exists) |
| BLOCK 0 `TIPO_ERRO` | `'std'` or `'sem'` for the error bars | `[output] error_type` | ✅ |
| BLOCK 0 `MODO_DETECCAO='canny'` | Canny detection (fallback) | — | ❌ |
| BLOCK 0 `METODO_DOTS='morfologico'` | blob-based dots (`detectar_dots.m`) | `dots.DotTracker` (dot without template) | ✅ |
| BLOCK 0 `offset_*_default` | default walls without a `.mat` | — | ❌ (the `.mat` is required) |
| BLOCK 3 | natural frequency f₁ of mode 1 | `physics.natural_frequency` | ✅ |
| BLOCK 3.5 | wall calibration (`calibrar_paredes.m`) | `calibrate.calibrate_walls` (`slosh calibrate`) | ✅ (2026-11-20) |
| BLOCK 3.7 | free-decay calibration + checks | `calibrate.calibrate_rest`; checks in `calibration.check_compatible` | ✅ (2026-11-20) |
| BLOCK 4.0 | per-frequency x ROI and `y_max_busca` | `Config.roi_for`, `y_max_for` | ✅ |
| BLOCK 4.1 | px_to_mm from `dist_dots_mm` | — | 🗑️ dead code in V12: overwritten by 4.2 |
| BLOCK 4.35 + PART 1 | two-stage acquisition, adaptive anchor, gates, reconstruction | `dots.DotTracker` | ✅ |
| PART 2 | `detectar_superficie` (5 modes) | `surface.detect_surface` | ✅ (`M_zero_cross` with a parity TODO at the window ends) |
| PART 3 | filloutliers → pchip → movmedian → global jump → mask | `surface.filter_profile` + `TemporalCheck` | ✅ with `temporal_check = "v12"`; the default `"robust"` differs on purpose (no extrapolation at the walls, no lock on a kept profile) |
| PART 4 | CM x/y, L/R amplitudes, crest/trough P99/P1, η(x,t) | `physics.frame_metrics` + `pipeline` | ✅ |
| PART 5 | frame-by-frame display (`MOSTRAR_FRAMES`) | `viewer.FrameViewer` (`--show-frames`) | ✅ (2026-11-18) |
| BLOCK 4.5 | DC removal | `pipeline` | ✅ |
| BLOCK 4.6 | phase Δφ (joint fit) | `physics.phase_fit` | ✅ |
| BLOCK 4.6 | phase error (fit on 2-period segments) | `physics.phase_segment_deviations` | ✅ |
| BLOCK 4.7 / 4.7-Y | X̂, Ŷ | `physics.semi_amplitude` | ✅ |
| BLOCK 4.7 / 4.7-Y | X̂ and Ŷ errors (spread of peaks + troughs) | `physics.semi_amplitude_samples` | ✅ |
| BLOCK 4.8 | crest/trough = mean of 1 peak per cycle (`picos_por_ciclo`) | `stats.peaks_per_cycle` | ✅ |
| BLOCK 4.8 | crest and trough errors | `stats.error_bar` | ✅ |
| BLOCK 4.9 | 6 `.dat` files per video | `save_video_result` (+ `.npz`) | ✅ except `dados_amplitudes_<f>.dat` (see note) |
| BLOCK 4.9 | per-video figures (F2, F3, F5, F5-Y, tank, F8) | `plots.video_figures` | ✅ (2026-11-19) |
| BLOCK 4.9/5 | incremental response curves (F4, F9, F10, F10-Y) | `plots.response_figures` | ✅ (2026-11-19) |
| BLOCK 6 | 8 response `.dat` files (with error columns) | `save_summary` | ✅ |

### Output file names

Python writes English names and reads both (see `slosh/filenames.py`):

| V12 (MATLAB) | slosh |
|---|---|
| `dados_movimento_cm_<f>.dat` | `cm_x_<f>.dat` |
| `dados_movimento_cm_y_<f>.dat` | `cm_y_<f>.dat` |
| `dados_movimento_tanque_<f>.dat` | `tank_<f>.dat` |
| `dados_amp_lr_<f>.dat` | `amp_left_right_<f>.dat` |
| `dados_cristas_vales_<f>.dat` | `crests_troughs_<f>.dat` |
| `dados_eta_perfil_<f>.dat` | `eta_profile_<f>.dat` |
| `dados_cm_total_percent.dat` | `response_cm_x.dat` |
| `dados_cm_y_total_percent.dat` | `response_cm_y.dat` |
| `dados_superficie_percent.dat` | `response_surface.dat` |
| `dados_fase.dat` | `response_phase.dat` |
| `dados_media_maior_menor.dat` | `response_crest_trough_mm.dat` |
| `dados_media_altura.dat` | `response_wave_height.dat` |
| `dados_media_deslocamento_cm(_y).dat` | `response_mean_abs_cm_x/y.dat` |

The error columns come last, so readers that use only `D(:,1)`/`D(:,2)` keep
working. The file contents (columns and the `%.7e` text format) are the same
as in V12.

**Note on `dados_amplitudes_<f>.dat`:** V12 writes the WHOLE
`media_maior_amp_mm_array` vector (all frequencies up to the current one) into
it, not one value per frequency. It looks like a leftover of older versions,
and no script in the folder reads it. Decision: not ported.

### About the reference data

None of the `.dat` files in `0_64_por_cento/*/dados_brutos` was produced by the
November V12: they are all from June and have the old format (2 columns). The
"new" error bars exist only in `dados_barras_erro_<type>.dat` and in
`resumo_barras_erro_*.csv`, produced **offline** by
`calcular_barras_erro_alturas.m` from the June series. This makes validation
easy: the Python functions can be checked against those files **without
running any video** (`tools/validate_error_bars.py`).

---

## 2. Functions and scripts outside V12

### Used by V12

| `.m` | Python | Status |
|---|---|---|
| `detectar_superficie.m` | `surface.py` | ✅ |
| `detectar_dots_template.m` | `dots.match_template_local`, `detect_dots_template` | ✅ |
| `realce_dot.m` | `dots.enhance_dot` | ⚠️ `strel('disk',12)` × OpenCV 25×25 ellipse (recalibrate if the enhancement is used) |
| `obter_roi_adaptativa.m`, `obter_y_max_busca.m` | `Config` | ✅ |
| `picos_por_ciclo.m` | `stats.peaks_per_cycle` (+ `matlab_compat.findpeaks`) | ✅ |
| `erro_media.m` | `stats.error_bar` | ✅ |
| `detectar_dots.m` (morphological) | `dots.detect_dots_blobs` | ✅ used by the calibration, by the tracker for a dot without template, and as fallback when the template loses both dots (slosh addition) |
| `calibrar_paredes.m` (4 clicks + templates) | `calibrate.calibrate_walls` + `calibration_picker` | ✅ |
| `extrair_template_dot.m` | `dots.extract_template` | ✅ |
| `calibrar_por_decaimento.m` (22 kB) | `calibrate.calibrate_rest` | ✅ |
| `plot_amp_lr`, `plot_cristas_vales`, `plot_cm`, `plot_cm_y`, `plot_tanque`, `plot_histerese` | `plots.plot_amp_left_right`, `plot_crests_troughs`, `plot_cm_x`, `plot_cm_y`, `plot_tank`, `plot_hysteresis` | ✅ |
| `plot_curva_resposta`, `plot_diagrama_fase`, `plot_curva_cm`, `plot_curva_cm_y` (with error bars) | `plots.plot_surface_response`, `plot_phase_response`, `plot_cm_x_response`, `plot_cm_y_response` | ✅ |

### Analysis and post-processing (run on the `.dat` files)

| `.m` | What it does | Status |
|---|---|---|
| `calcular_barras_erro_alturas.m` | offline error bars for every depth, checks against the response files, writes `dados_barras_erro_<type>.dat`, figures and CSV | ⚠️ the computation is in `analysis/error_bars.py`; figures, CSV summary and a CLI command are missing |
| `AMORTECIMENTO_064.m` | δ₁ from the exponential envelope of the free decay | ❌ |
| `ajustar_duffing.m` + `duffing_raizes.m` | [ε, γ₁] fit with implicit residual and multistart | ❌ |
| `DUFFING_FIT_V4.m` | batch Duffing fit per depth, table + ε × h plot | ❌ |
| `FIT_EPS_ALTURAS.m` | ε per depth with validity criteria and 95 % CI | ❌ |
| `plot_fase_teorica.m` | theoretical phase (eq. 4.8) × measured phase | ❌ |
| `ver_perfis_eta.m` | η(x,t) viewer | ❌ (easy: reads the `.npz`; can reuse `viewer.py`) |
| `FIGURA_INTERFACE_4000.m` | paper figure (frames + detected surface) | ❌ |
| `plot_comparacao_paper_400.m` | X̂ of the 400 mm series × paper data (values typed in the code) | ❌ |
| `OBTER_ROI_COMPLETO.m` | interactive choice of the ROIs and of y_ref | ❌ (useful for new setups) |

### Legacy: do not port

| `.m` | Reason |
|---|---|
| `COD_IRPHE_V1_LEGACY.m`, `COD_IRPHE_V10_9.m`, `COD_IRPHE_V10_9_integ.m` | older versions of V12 |
| `DUFFING_FIT_V3.m`, `duffing_amplitude.m`, `calc_residuo.m` | replaced by `ajustar_duffing` + `duffing_raizes` (V4) |
| `obter a roi.m` | replaced by `OBTER_ROI_COMPLETO.m` |
| `y_ref_override` (V12) | declared and never used |

---

## 3. Proposed package layout

The current design (pure functions in `surface`/`dots`/`physics`, I/O in
`pipeline`/`video`, 0-based everywhere) is good and should be kept. New
modules come in as:

```
src/slosh/
  config.py          (one TOML per depth in configs/)
  calibration/       NEW package
    matlab.py        reading of the .mat files (the current calibration.py)
    walls.py         calibrar_paredes + extrair_template_dot (clicks in the GUI)
    decay.py         calibrar_por_decaimento
    store.py         own calibration file (JSON/NPZ) with ROI and enhancement stamp
  analysis/          only reads .dat/.npz, never video
    damping.py       AMORTECIMENTO_064
    duffing.py       ajustar_duffing, duffing_raizes, batch per depth, 95 % CI
    phase_theory.py  plot_fase_teorica
    error_bars.py    calcular_barras_erro_alturas
  cli.py             slosh run | plot | gui | calibrate | error-bars | damping | duffing
configs/
  064_0900.toml  064_1150.toml  064_1250.toml  064_1350.toml  064_1465.toml  064_4000.toml
```

The parameters of the other depths (frequency lists and t_inicio/t_final
windows) only exist as commented blocks in V12 and should go into those TOML
files.

---

## 4. Suggested order

1. ✅ (2026-11-14) **Parity with the current V12** (no video).
2. **TOML for every depth** and the full series of each one, compared with
   `dados_brutos` (`tools/compare_matlab.py`).
3. ✅ (2026-11-19) **Figures.**
4. **Analysis** (`analysis/`): offline error bars, damping, Duffing, theoretical phase.
5. **Own calibrations** (`calibration/walls.py`, `decay.py`): the last MATLAB
   dependency. Validate by regenerating the current `.mat` files.
6. **Fallbacks and tools:** morphological dots, Canny, ROI picking, paper
   figure. (The frame-by-frame display was done on 2026-11-18.)

---

## Update of 2026-11-14: parity with the November V12

Done: `stats.py` (error bar, per-cycle peaks), `matlab_compat.findpeaks` (same
plateau rule and same `MinPeakDistance` rule as MATLAB, which drops distances
`<= d`; SciPy's `distance` uses `< d`), `physics.phase_segment_deviations`,
`physics.semi_amplitude_samples`, per-cycle crests/troughs in the pipeline,
error columns in the response files, error type in the TOML and
`analysis/error_bars.py` + `tools/validate_error_bars.py`.

Validation:

- **Without video, 6 depths, 98 frequencies, `std` and `sem`:** the bars
  recomputed from the MATLAB `.dat` series match `dados_barras_erro_*.dat` to
  the file precision (max. 5e-6° on the phase, < 5e-7 p.p. elsewhere).
- **With video, full 0960:** the values are within ≤ 0.03 p.p. of MATLAB. The
  error bars are within ≤ 0.018 p.p.; the largest relative difference is the
  X̂ error (0.036 × 0.049), which depends on which peaks pass the prominence test.
- **Per-frame processing unchanged:** old and new code give identical series on
  the same frames, up to the DC constant.

Findings:

- **Environment dependence.** The same code, run in an environment installed
  on 2026-11-14 (OpenCV 5.0.0, NumPy 2.5.4, SciPy 1.18.1), has an RMS of
  0.18 mm on the CM-x series against MATLAB; the October run had 0.05 mm. The
  suspect is OpenCV's video decoder. To investigate and pin the versions.
- **Phase-error bias.** Even on a noise-free signal the phase error does not
  reach zero (~1°): the linear `detrend` on segments of only 2 periods removes
  part of the cosine itself. The effect is the same in V12 and acts as a
  "floor" of the error bar.

---

## Update of 2026-11-18: display and a new test run

Done: `viewer.py` (PART 5 of V12: translucent liquid, walls, profile, y_ref,
centres, dots and CM), `--show-frames` / `--display-step` and `[display]` in
the TOML, `tests/test_viewer.py`.

End-to-end run, 4000/0960, 1801 frames, MATLAB calibration:

- Response values equal to MATLAB within the error bars: Δφ −147.04° (MATLAB
  −147.04°), X̂ 4.834 % (4.831), crest 31.00 % (30.99), trough 16.01 % (16.04).
- Series: tank RMS 0.005 mm; CM-x RMS 0.18 mm (r = 0.99995), same value as
  the 2026-11-14 environment. The differences are concentrated in a few frames
  (max. 5 mm on CM-x; `amp right` reaches 250 mm in one isolated frame).
- Time: ~200 ms/frame on this machine (read 107 ms, surface 83 ms), about
  6 min per frequency.

Findings:

- **The px→mm scale is not calibrated.** With `dist_dots_mm = NaN` in V12,
  every depth uses the fallback 0.431034 mm/px (= 500/1160). The clicked walls
  give 1143–1160 px, so the real scale differs by up to 1.5 % (depth 1350) and
  the x axis of η(x,t) (which assumes walls = 500 mm) does not use the same
  scale as the vertical axis. Proposal:
  `px_to_mm = tank_width_mm / (offset_R_px − offset_L_px)` in the Python
  calibration.
- **`y_ref` is a rounded scalar.** The per-column rest profile is computed and
  discarded; a slightly tilted camera becomes a false ζ next to the walls.
  Proposal: keep the per-column rest profile.
- **Detection defect visible in the display:** on steep crests next to the
  wall (e.g. 0960, frame 3000) the profile dips below the real crest. It
  happens the same way in MATLAB (it comes from the algorithm, not the port).
  **Fixed in slosh (2026-11-27):** it was the first frame only — with no
  previous profile the ±200 px band is centred on still water (rows 280–680)
  and the crest was at row ~170. The first frame now searches the whole ROI
  height. 0960: X̂, Ŷ, crest and trough unchanged; mean |ΔX| CM 15.62 → 15.66 mm;
  the jumps at frames 3028–3030 and 3179–3181 are real (a jet up the right wall).

---

## Update of 2026-11-19: figures

Done: `plots.py` with the 10 `plot_*.m` functions (same colours, labels and
limits), MATLAB axes style (limits aligned to the ticks, inward mirrored
ticks, labels without trailing zeros, 875×656 px PNG), automatic generation in
the pipeline (`[output] save_figures`, `figure_prefix`, `--no-figures`) and
the `slosh plot` command, which redraws everything from the `.dat` files
(MATLAB files accepted, with or without error columns).

Checked against the MATLAB PNGs of depth 4000 (`slosh plot --data
dados_brutos`): same 112 figures and same data; the response curves with error
bars were checked with `dados_barras_erro_std.dat` (4000 and 1465). Remaining
difference: Arial instead of MATLAB's Helvetica.

---

## Update of 2026-11-20: English code base

Done: code, comments, docstrings, log messages, CLI options, GUI and docs in
English. Output files get English names (`filenames.py`), and every reader
still accepts the legacy MATLAB names. Config files with the old Portuguese
keys still load (`config.normalize_legacy`) and `slosh run` lists the keys to
rename. GUI preferences saved by earlier versions are migrated. New tests:
`test_config.py`, `test_filenames.py` (50 tests in total).

Regression check, 4000/0960 + 0970, 300 frames each, run before and after the
refactor (and after it with both the English and the legacy config):

- the 20 `.dat` files are **byte-identical** (old name ↔ new name) and the 2
  `.npz` archives have identical arrays (old key ↔ new key);
- `tools/validate_error_bars.py` gives the same largest difference against
  MATLAB before and after (4.94e-06).

Bug found by the new tests and fixed: `response_figures_from_files` crashed
when the surface response file was missing but the phase file existed.

---

## Update of 2026-11-20: calibration without MATLAB

Ported: `calibrar_paredes.m` (`calibrate.calibrate_walls`),
`calibrar_por_decaimento.m` (`calibrate.calibrate_rest`),
`extrair_template_dot.m` (`dots.extract_template`) and `detectar_dots.m`
(`dots.detect_dots_blobs`, with the exact `regionprops` eccentricity and the
MATLAB label order). Command: `slosh calibrate`. Output: `calibration.json`
(+ `calibration_check.png`); `--export-matlab` writes the two `.mat` files
with the MATLAB names. The pipeline reads the JSON first and the MATLAB files
only while it does not exist (`calibration.load_for_config`).

Reference: the MATLAB functions themselves, run non-interactively (the
`ginput` of `calibrar_paredes.m` replaced by four fixed clicks), with the
parameters of V12 (4000, decay video `1000d`).

**A. Same pixels** (Python run on the frames decoded by MATLAB):

- walls: offsets, centre column, dot positions and both 25×25 templates
  **identical**;
- rest state, morphological dots (= how the June `calibracao_decaimento.mat`
  was made), 20 frames: `y_ref`, centre, the four dot coordinates and both
  templates **identical**;
- rest state, template tracking: `y_ref` and templates identical; the
  sub-pixel positions differ by ≤ 0.002 px (MATLAB `normxcorr2` in double vs
  `cv2.matchTemplate` in float32 — the same, already known, difference as in
  the tracking).

**B. Real use** (each program with its own decoder, 180 frames): `y_ref`,
offsets and frame range identical; centre and dots within 0.07 px; the
template pixel values differ (decoder, below). `--walls-from-mat` reproduces
the June MATLAB calibration: `y_ref` 481 = 481, centre 967.920 vs 967.914 px.

Details of V12 reproduced on purpose:

- in this setup the surface is **above** the dots, so the "bootstrap" band
  `[y_dot_max − y_min + 20, y_max_busca]` is empty and its estimate is NaN;
  the first rest frame then searches the whole band `[5, y_max_busca]`
  because MATLAB `max(5, NaN) = 5`. `surface.detect_surface` now treats a
  NaN reference the same way (the processing never passes NaN, so it is
  unchanged);
- rest frames = the last `rest_frames` frames *before* the last one
  (`floor(Duration·fs) − n`, 5611–5790 of 5791).

Changed on purpose: the dot clicks are converted to the dot ROI in general
(V12 assumed `x_dot_min == x_min`); with `dots_distance_mm` the scale uses
the median rest positions of the dots (V12 used one frame; the option was
never used in V12); the calibration also records the top of the surface ROI
and refuses a config where it changed (`y_ref` is a row of the ROI).

**Decoder finding (affects all Python vs MATLAB comparisons):** OpenCV
(FFmpeg) and MATLAB `VideoReader` do not return the same RGB values for these
videos: only 25 % of the pixels are equal, up to 31 levels apart, and the
difference is a cross-channel linear mix (R_opencv ≈ 0.90 R + 0.11 G +
0.07 B of MATLAB) — the signature of a different YUV→RGB matrix (BT.601 vs
BT.709), not of noise. This explains the small residual differences between
the Python and MATLAB processing of the same video. Not changed yet.

---

## Update of 2026-11-20: video decoders and surface filters

**Decoder.** The IRPHE videos are HEVC 4K, yuv420p, limited range, tagged
BT.709, with a −90° rotation tag. OpenCV ignores the tag and always converts
with BT.601; MATLAB `VideoReader` (Media Foundation) uses BT.709. New
`[reading] decoder`: `opencv` (default, older results), `auto` (matrix/range
from the file, PyAV + own NumPy conversion, nearest-neighbour chroma, round to
nearest), `bt709`, `bt601`. Only the union of the surface and dot ROIs is
converted.

Frame 5 of 4000/0900 against the MATLAB frame:

| Decoder | Pixels identical | Within 1 level | Mean abs. diff |
|---|---|---|---|
| opencv | 25.0 % | 55.9 % | 1.59 |
| PyAV + swscale, BT.709 | 31.0 % | 84.8 % | 0.85 |
| `auto` (own conversion, BT.709) | **94.8 %** | **99.7 %** | **0.06** |

The remaining 0.4 % of pixels (> 2 levels) are HEVC decoder differences
(libavcodec vs Media Foundation), not the conversion. Seeking gives the same
frame indices as OpenCV (checked at k = 1, 2, 300, 3001, 5400, 9040).
Speed, frames 3001–3060: opencv 62 ms/frame, `auto` (ROIs) 49 ms/frame,
`auto` full frame 311 ms/frame (only used for single frames).

Full 4000/0960 (1801 frames, MATLAB calibration), series against MATLAB:

| Series | opencv RMS / max | `auto` RMS / max |
|---|---|---|
| CM x | 0.177 / 5.02 mm | **0.112 / 3.20 mm** |
| CM y | 0.098 / 2.55 mm | 0.084 / 2.91 mm |
| tank | 0.005 / 0.037 mm | 0.005 / 0.036 mm |
| crest | 0.188 / 5.78 %w | **0.061 / 1.38 %w** |
| trough | 0.131 / 3.53 %w | 0.081 / 2.41 %w |
| amp right | 9.65 / 250.8 mm | **2.73 / 63.3 mm** |

The isolated frame where the right amplitude jumped by 250 mm (2026-11-18
finding) disappears. Response values unchanged within the error bars
(Δφ −147.05°, X̂ 4.834 %, crest 30.98 %, trough 16.03 %). This explains the
"environment dependence" of 2026-11-14 (0.05 → 0.18 mm): the OpenCV colour
conversion, not the algorithm. Calibration with `auto`: y_ref and walls equal,
centre −0.019 px from MATLAB (opencv +0.007 px).

**Filters.** `filter_mode` is now `<channel>_drop|rise` (+ `M_zero_cross`),
channels V, S, RG, M (V12, thresholds unchanged), L, R, G, B, Lab_L, Lab_a,
Lab_b and `color` (projection air → liquid colour, `[detection] liquid_rgb`
/ `air_rgb`). `[detection] threshold` overrides the threshold. The V12 modes
give the same profiles as before (integer path unchanged). `slosh calibrate`
prints the median liquid/air colours at rest (4000/1000d with `auto`: liquid
[255, 199, 0], air [255, 250, 183]). The calibration file records decoder and
filter; `slosh run` warns when the config differs.

## Update of 2026-11-25: blob detection in the tracker

`dots.DotTracker` no longer requires the templates:

* **Dot without template** (calibration made by blobs): that dot is tracked
  with `detect_dots_blobs` every frame (V12 `METODO_DOTS='morfologico'`),
  through the same step/jump gates and reconstruction. Checked on 064_4000
  0900 (150 frames): tank position within 0.09 mm and CM x within 0.009 mm
  of the template run.
* **Fallback (slosh addition, not in V12):** when the template loses BOTH
  dots in a frame, blobs are tried before the last position is held
  (`TrackerParams.blob_fallback`, default on; `blob_max_dy` = 20 px). Frames
  where only one dot is lost are unchanged (rebuilt from the other one).
  With templates that always match, the results are identical to before.
* The log reports, per video, the frames where both dots were lost, how many
  the fallback found and how many kept the last position (warning above 5 %).
