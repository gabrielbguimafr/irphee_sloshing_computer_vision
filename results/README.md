# results

Default place for what `slosh` writes, one folder per test series
(the `name` of its configuration file):

```
results/
  064_4000/
    data/       time series and response curves (.dat), result_<f>.npz,
                calibration.json (+ calibration_check.png)
    figures/    .png figures
```

The configuration files in `configs/` point here (`[paths] output_data` and
`output_figures`). Another folder can be chosen without editing them:
*Change…* next to *Output* on the Processing page of the interface, or
`slosh run <config> --output <folder>` (which writes `<folder>/data` and
`<folder>/figures`).

Everything in this folder except this file is ignored by git: results and
calibrations are data, not code. The videos stay where they are (the
`[paths] video` pattern of the configuration).
