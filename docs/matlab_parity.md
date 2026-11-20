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
| BLOCK 0 `METODO_DOTS='morfologico'` | blob-based dots (`detectar_dots.m`) | `NotImplementedError` | ❌ |
| BLOCK 0 `offset_*_default` | default walls without a `.mat` | — | ❌ (the `.mat` is required) |
| BLOCK 3 | natural frequency f₁ of mode 1 | `physics.natural_frequency` | ✅ |
| BLOCK 3.5 | wall calibration (`calibrar_paredes.m`) | only **reads** `offsets_paredes.mat` | ⚠️ |
| BLOCK 3.7 | free-decay calibration + checks | only **reads** the `.mat`; checks ✅ | ⚠️ |
| BLOCK 4.0 | per-frequency x ROI and `y_max_busca` | `Config.roi_for`, `y_max_for` | ✅ |
| BLOCK 4.1 | px_to_mm from `dist_dots_mm` | — | 🗑️ dead code in V12: overwritten by 4.2 |
| BLOCK 4.35 + PART 1 | two-stage acquisition, adaptive anchor, gates, reconstruction | `dots.DotTracker` | ✅ |
| PART 2 | `detectar_superficie` (5 modes) | `surface.detect_surface` | ✅ (`M_zero_cross` with a parity TODO at the window ends) |
| PART 3 | filloutliers → pchip → movmedian → global jump → mask | `surface.postprocess_profile` | ✅ |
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
| `detectar_dots.m` (morphological) | — | ❌ |
| `calibrar_paredes.m` (4 clicks + templates) | — | ❌ |
| `extrair_template_dot.m` | — | ❌ |
| `calibrar_por_decaimento.m` (22 kB) | — | ❌ |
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
