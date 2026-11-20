# Contributing to slosh

## Workflow

1. Create a branch from `main`.
2. Run `pytest` before and after your change.
3. If the change affects numerical results, run the reference series and
   attach to the pull request the output of
   `python tools/compare_matlab.py <data_before> <data_after> <freqs>`
   (it works for any pair of result folders).
4. Describe in the PR what changed physically (what is measured, in which
   unit, with which sign convention).

## Code rules

- Code, comments, docstrings, messages and the interface are in **English**.
- **0-based** indices across the package. Convert MATLAB values only in
  `config.py`/`calibration.py`.
- Pixel positions live in variables with the `_px` suffix or inside an explicit
  ROI; millimetres with `_mm`.
- No `np.round` on indices: use `matlab_compat.round_half_away`.
- New detection algorithms come in as a **new mode** (e.g.
  `filter_mode = "new"`), without replacing the existing one, until validated.
- Pure functions (no I/O) in `surface.py`, `dots.py` and `physics.py`. Reading
  and writing stay in `pipeline.py`/`video.py`.
- Output file names are defined only in `filenames.py`, together with their
  legacy names, so that older result folders keep working.

## Tests

- `tests/` uses synthetic images and runs in seconds. Every new function in
  `surface`/`dots`/`physics` must get a test.
- Tests with real video stay out of CI. Use `--max-frames` to iterate quickly.
